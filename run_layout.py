"""Run directory, layout 1.1: write-once files + one mutable pointer (`summary.json`, the RunManifest).

Invariant W: a file a committed manifest names as effective (`files`, `material`) is never written again; a stage
checkpoints only its working file (`working`), and every organizer attempt r writes the fresh family
`organization.<r>*` -> no file of an earlier attempt is touched. Invariant C: commit replaces the manifest atomically,
only after every file it names exists (seal before commit) -> a hard stop leaves the previous or the next manifest, each
naming a complete set. Links are bare names relative to the directory -> the directory can be moved.
Single writer per run assumed (no lock). Every write goes through run_records.write_text (temp + os.replace).
"""
from __future__ import annotations

import re
from pathlib import Path

from run_records import write_text
from stage_artifacts import RunManifest, bare_name, check_manifest, load_manifest, save_manifest

MANIFEST = 'summary.json'
_ATTEMPT = re.compile(r'organization\.(\d+)(?:\.|$)')  # organization.<r>.json and its derived family


class RunDirectory:
    def __init__(self, directory, manifest: RunManifest | None):
        self.directory = Path(directory)
        self.manifest = manifest  # last committed manifest; None before the first commit

    @classmethod
    def create(cls, directory) -> RunDirectory:
        """New run in an empty (or new) directory: previous run evidence is never mixed in or overwritten."""
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        if any(directory.iterdir()):
            raise ValueError('Use an empty output directory to preserve previous run evidence')
        return cls(directory, None)

    @classmethod
    def open(cls, directory) -> RunDirectory:
        """Existing layout 1.1 run; a legacy summary fails the manifest's version gate."""
        directory = Path(directory)
        return cls(directory, load_manifest(directory / MANIFEST))

    def path(self, name) -> Path:
        if not bare_name(name):
            raise ValueError(f'Run file name must be a bare file name, got {name!r}')
        return self.directory / name

    def next_attempt(self) -> int:
        """1 + the highest organizer attempt on disk or in the manifest, orphans of crashed attempts included ->
        an attempt number is never reused."""
        names = {p.name for p in self.directory.iterdir()}
        if self.manifest is not None:
            names |= self.manifest.effective_names() | set(self.manifest.working.model_dump(exclude_none=True).values())
        return 1 + max((int(m.group(1)) for m in map(_ATTEMPT.match, names) if m), default=0)

    def seal(self, name, text):
        """Write a complete file once; an existing target is refused (os.replace would overwrite it)."""
        path = self.path(name)
        if path.exists():
            raise FileExistsError(f'Sealed run file already exists: {path}')
        write_text(path, text)

    def ckpt(self, name, text):
        """Atomic replace of a working (progress) file; a file the committed manifest makes effective is refused."""
        if self.manifest is not None and name in self.manifest.effective_names():
            raise ValueError(f'Run file {name} is sealed by the committed manifest; write a new revision instead')
        write_text(self.path(name), text)

    def commit(self, document) -> RunManifest:
        """Atomic replace of summary.json after the gate: same run identity as the last commit, every effective file
        complete on disk."""
        manifest = check_manifest(document)
        if self.manifest is not None and (manifest.run_id, manifest.question) != (self.manifest.run_id,
                                                                                    self.manifest.question):
            raise ValueError('A run manifest commit must keep the run id and question')
        missing = sorted(n for n in manifest.effective_names() if not self.path(n).is_file())
        if missing:
            raise ValueError(f'Commit names files not sealed yet: {missing}')
        save_manifest(manifest.document(), self.directory / MANIFEST)
        self.manifest = manifest
        return manifest
