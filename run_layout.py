"""Run directory, layout 1.1: write-once files + one mutable pointer (`summary.json`, the RunManifest).

Invariant W: only working files are ever replaced. Writable = the committed manifest's `working` names + names this
writer created by ckpt since its last commit (a new name nothing claims becomes one). Every other name -- on disk or
linked by the manifest: sealed files current or superseded (a once-effective preparation stays as cited), the manifest
itself, orphans of crashed attempts -- is written at most once, by seal. A commit may name a working file only if it is
absent or writable already. Organizer attempt r writes the fresh family `organization.<r>*`; the highest attempt a
manifest records never falls across commits -> an attempt number is never reused. Invariant C: commit replaces the
manifest atomically, only after every file it names exists (seal before commit) -> a hard stop leaves the previous or
the next manifest, each naming a complete set. Links are bare names relative to the directory -> the directory can be
moved; names are compared casefolded (one file on a case-insensitive file system). The committed manifest is held as a
private copy and handed out as copies -> no caller edit reaches the identity gate.
Single writer per run assumed (no lock). Every write goes through run_records.write_text (temp + os.replace).
"""
from __future__ import annotations

import re
from pathlib import Path

from run_records import write_text
from stage_artifacts import MANIFEST, RunManifest, bare_name, check_manifest, load_manifest, save_manifest

_ATTEMPT = re.compile(r'organization\.(\d+)(?:\.|$)', re.IGNORECASE)  # organization.<r>.json and its derived family


def _highest_attempt(manifest: RunManifest | None, names=()) -> int:
    """Highest organizer attempt among `names` and the manifest's links and organization stage; 0 when none."""
    names, numbers = set(names), []
    if manifest is not None:
        names |= manifest.effective_names() | manifest.working_names()
        if manifest.stages.organization is not None:
            numbers.append(manifest.stages.organization.attempt)
    return max(numbers + [int(m.group(1)) for m in map(_ATTEMPT.match, names) if m], default=0)


class RunDirectory:
    def __init__(self, directory, manifest: RunManifest | None):
        self.directory = Path(directory)
        self._manifest = manifest  # last committed manifest; None before the first commit
        self._fresh: set[str] = set()  # created by ckpt since the last commit: writable though no manifest names them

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

    @property
    def manifest(self) -> RunManifest | None:
        """Copy of the last committed manifest; None before the first commit."""
        return None if self._manifest is None else self._manifest.model_copy(deep=True)

    def path(self, name) -> Path:
        if not bare_name(name):
            raise ValueError(f'Run file name must be a bare file name, got {name!r}')
        return self.directory / name

    def _writable(self) -> set[str]:
        return self._fresh | (self._manifest.working_names() if self._manifest is not None else set())

    def _claimed(self) -> set[str]:
        """Casefolded names already taken: on disk, linked by the committed manifest, or the manifest itself."""
        names = {p.name for p in self.directory.iterdir()} | {MANIFEST}
        if self._manifest is not None:
            names |= self._manifest.effective_names() | self._manifest.working_names()
        return {n.casefold() for n in names}

    def next_attempt(self) -> int:
        """1 + the highest organizer attempt on disk or recorded by the manifest, orphans of crashed attempts
        included -> an attempt number is never reused."""
        return 1 + _highest_attempt(self._manifest, (p.name for p in self.directory.iterdir()))

    def seal(self, name, text):
        """Write a complete file once; a name already taken in any spelling is refused (os.replace would overwrite)."""
        path = self.path(name)
        if name.casefold() in self._claimed():
            raise FileExistsError(f'Run file name already taken (on disk or linked by the manifest): {path}')
        write_text(path, text)

    def ckpt(self, name, text):
        """Atomic replace of a working (progress) file; any other taken name is refused (invariant W)."""
        path = self.path(name)
        fresh = name not in self._writable()
        if fresh and name.casefold() in self._claimed():
            raise ValueError(f'Run file {name} is not a working file (sealed, superseded or linked by the manifest); '
                             'write a new revision instead')
        write_text(path, text)
        if fresh:
            self._fresh.add(name)

    def commit(self, document) -> RunManifest:
        """Atomic replace of summary.json after the gate: same run identity and no lower organizer attempt than the
        last commit, every effective file complete on disk, every working file absent or writable already."""
        manifest, last = check_manifest(document), self._manifest
        if last is not None and (manifest.run_id, manifest.question) != (last.run_id, last.question):
            raise ValueError('A run manifest commit must keep the run id and question')
        if _highest_attempt(manifest) < _highest_attempt(last):
            raise ValueError(f'A run manifest commit must keep organizer attempt {_highest_attempt(last)} recorded '
                             '(stages.organization.attempt or an organization.<r> link)')
        missing = sorted(n for n in manifest.effective_names() if not self.path(n).is_file())
        if missing:
            raise ValueError(f'Commit names files not sealed yet: {missing}')
        taken = sorted(n for n in manifest.working_names() - self._writable() if n.casefold() in self._claimed())
        if taken:
            raise ValueError(f'Commit names taken files as working (sealed, superseded or linked): {taken}')
        save_manifest(manifest.document(), self.directory / MANIFEST)
        self._manifest, self._fresh = manifest.model_copy(deep=True), set()
        return manifest
