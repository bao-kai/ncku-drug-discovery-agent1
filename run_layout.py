"""Run directory, layout 1.1: write-once files + one mutable pointer (`summary.json`, the RunManifest).

Invariant W: only working files are ever replaced. Writable = the committed manifest's `working` names + names this
writer created by ckpt since its last commit (a new name nothing claims becomes one). Every other name -- on disk or
linked by the manifest: sealed files current or superseded (a once-effective preparation stays as cited), the manifest
itself, orphans of crashed attempts -- is written at most once, by seal. A commit may name a working file only if it is
absent or writable already. Organizer attempt r writes the fresh family `organization.<r>*`; the highest attempt a
manifest records never falls across commits -> an attempt number is never reused. Invariant C: commit replaces the
manifest atomically, only after every file it names exists (seal before commit) -> a hard stop leaves the previous or
the next manifest, each naming a complete set. Links are bare names relative to the directory -> the directory can be
moved.
Identity: every link and write target is a run file name (stage_artifacts.run_file_name) -> one name = one directory
entry, so name equality is file identity; "on disk" = the file system's own lookup of the name (os.path.lexists), never
a comparison of spellings. A RunDirectory is built only by create / open: directory resolved to an absolute path once
(a later chdir never moves the run), baseline = the manifest on disk, held as a private copy and handed out as copies
-> no caller value reaches the identity gate.
Single writer per run assumed (no lock). Every write goes through run_records.write_text (temp + os.replace: replaces
the directory entry, never writes through a link).
Legacy run (unversioned / 1.0 summary): converted on a writer's first touch (open, decision Q3 a); reading never converts.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from run_records import write_text
from stage_artifacts import (MANIFEST, RunManifest, check_linked_manifest, check_manifest, is_run_manifest,
                             legacy_manifest, load_manifest, run_file_name, save_manifest, sealed_run_file)

_ATTEMPT = re.compile(r'organization\.(\d+)(?:\.|$)', re.IGNORECASE)  # organization.<r>.json and its derived family
LEGACY_SUMMARY = 'summary.legacy.json'  # files.converted_from: the legacy summary's bytes as they were before conversion


def _highest_attempt(manifest: RunManifest | None, names=()) -> int:
    """Highest organizer attempt among `names` and the manifest's links and organization stage; 0 when none."""
    names, numbers = set(names), []
    if manifest is not None:
        names |= manifest.effective_names() | manifest.working_names()
        if manifest.stages.organization is not None:
            numbers.append(manifest.stages.organization.attempt)
    return max(numbers + [int(m.group(1)) for m in map(_ATTEMPT.match, names) if m], default=0)


class RunDirectory:
    def __init__(self, *args, **kwargs):
        raise TypeError('Build a RunDirectory with RunDirectory.create or RunDirectory.open: directory and baseline '
                        'come from disk')

    @classmethod
    def _bind(cls, directory: Path, manifest: RunManifest | None) -> RunDirectory:
        run = object.__new__(cls)
        run._directory = directory.resolve()  # absolute once: cwd changes never retarget this run
        run._manifest = manifest  # last committed manifest; None before the first commit
        run._fresh = set()  # created by ckpt since the last commit: writable though no manifest names them
        return run

    @classmethod
    def create(cls, directory) -> RunDirectory:
        """New run in an empty (or new) directory: previous run evidence is never mixed in or overwritten."""
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        if any(directory.iterdir()):
            raise ValueError('Use an empty output directory to preserve previous run evidence')
        return cls._bind(directory, None)

    @classmethod
    def open(cls, directory) -> RunDirectory:
        """Existing run, for a writer: layout 1.1 as committed; a legacy summary is converted first (_convert_legacy)."""
        directory = Path(directory).resolve()
        raw = (directory / MANIFEST).read_bytes()
        if is_run_manifest(json.loads(raw.decode('utf-8'))):
            return cls._bind(directory, load_manifest(directory / MANIFEST))
        return cls._convert_legacy(directory, raw)

    @classmethod
    def _convert_legacy(cls, directory, raw) -> RunDirectory:
        """Legacy run -> layout 1.1 (R2 §6): seal summary.legacy.json = the summary's bytes, then COMMIT the first
        manifest (stage_artifacts.legacy_manifest) once the 1.1 reader loads it; legacy files stay as written, attempts
        start at organization.1. A stop before the commit leaves the legacy summary effective; the next touch reuses a
        byte-equal seal, any other existing summary.legacy.json is refused."""
        run = cls._bind(directory, None)
        document = legacy_manifest(directory / MANIFEST, LEGACY_SUMMARY)  # refusals before any write
        sealed = run.path(LEGACY_SUMMARY)
        if not os.path.lexists(sealed):
            run.seal(LEGACY_SUMMARY, raw.decode('utf-8'), newline='')  # no newline translation: the old bytes
        elif not sealed_run_file(sealed) or sealed.read_bytes() != raw:
            raise FileExistsError(f'{sealed} exists and is not this legacy summary; conversion refused')
        check_linked_manifest(directory / MANIFEST, document)  # the converted run loads before it becomes effective
        run.commit(document)
        return run

    @property
    def directory(self) -> Path:
        """Absolute run directory, bound at create / open."""
        return self._directory

    @property
    def manifest(self) -> RunManifest | None:
        """Copy of the last committed manifest; None before the first commit."""
        return None if self._manifest is None else self._manifest.model_copy(deep=True)

    def path(self, name) -> Path:
        if not run_file_name(name):
            raise ValueError(f'Not a run file name (lowercase [a-z0-9._-], .json or .md suffix, no directory part): '
                             f'{name!r}')
        return self._directory / name

    def _writable(self) -> set[str]:
        return self._fresh | (self._manifest.working_names() if self._manifest is not None else set())

    def _taken(self, name) -> bool:
        """`name` is the manifest, linked by the committed manifest, or resolves to an existing directory entry."""
        linked = set() if self._manifest is None else self._manifest.effective_names() | self._manifest.working_names()
        return name == MANIFEST or name in linked or os.path.lexists(self.path(name))

    def next_attempt(self) -> int:
        """1 + the highest organizer attempt on disk or recorded by the manifest, orphans of crashed attempts
        included -> an attempt number is never reused."""
        return 1 + _highest_attempt(self._manifest, (p.name for p in self._directory.iterdir()))

    def seal(self, name, text, newline=None):
        """Write a complete file once; a taken name is refused (os.replace would overwrite)."""
        path = self.path(name)
        if self._taken(name):
            raise FileExistsError(f'Run file name already taken (on disk or linked by the manifest): {path}')
        write_text(path, text, newline=newline)

    def ckpt(self, name, text):
        """Atomic replace of a working (progress) file; any other taken name is refused (invariant W)."""
        path = self.path(name)
        fresh = name not in self._writable()
        if fresh and self._taken(name):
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
        missing = sorted(n for n in manifest.effective_names() if not sealed_run_file(self.path(n)))
        if missing:
            raise ValueError(f'Commit names files not sealed yet: {missing}')
        taken = sorted(n for n in manifest.working_names() - self._writable() if self._taken(n))
        if taken:
            raise ValueError(f'Commit names taken files as working (sealed, superseded or linked): {taken}')
        save_manifest(manifest.document(), self._directory / MANIFEST)
        self._manifest, self._fresh = manifest.model_copy(deep=True), set()
        return manifest
