"""Read-only discovery of completed runs in the persistent results directory."""

import json
import os
import stat
import sys
from dataclasses import dataclass, field
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

APPEARANCE_LIMIT = 64 * 1024
_APPEARANCE_ATTEMPTS = 4
_DIRECTORY_FD = (
    hasattr(os, "O_DIRECTORY")
    and {os.open, os.stat, os.rename, os.unlink} <= os.supports_dir_fd
)
_STALE_RUN = "The saved run changed on disk. Remove it from Active Simulations and add it again."


def _appearance_path(directory: Path) -> Path:
    if Path(os.path.realpath(directory, strict=True)) != directory or not directory.is_dir():
        raise OSError("Unsafe run directory for appearance.json.")
    return directory / "appearance.json"


class _AppearanceReplaced(OSError):
    """The inspected inode was unlinked during atomic replacement."""


def _check_appearance_file(info: os.stat_result) -> None:
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink > 1
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise OSError("appearance.json must be a regular, unlinked file in the run directory.")
    if info.st_nlink == 0:
        raise _AppearanceReplaced("appearance.json changed during inspection. Retry the rename.")


def _writable_appearance(path: Path, directory_fd: int | None) -> None:
    for attempt in range(_APPEARANCE_ATTEMPTS):
        try:
            existing = os.stat(path, dir_fd=directory_fd, follow_symlinks=False)
        except FileNotFoundError:
            return
        try:
            _check_appearance_file(existing)
        except _AppearanceReplaced:
            if attempt == _APPEARANCE_ATTEMPTS - 1:
                raise
            continue
        if not existing.st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH):
            raise PermissionError("appearance.json is read-only.")
        return


def _same_metadata(before: os.stat_result, current: os.stat_result) -> bool:
    return (os.path.samestat(before, current)
            and before.st_mtime_ns == current.st_mtime_ns
            and before.st_ctime_ns == current.st_ctime_ns
            and before.st_size == current.st_size)


@dataclass(frozen=True, eq=False)
class _RunIdentity:
    directory: os.stat_result
    metadata: os.stat_result
    reports: os.stat_result | None
    metadata_digest: bytes


def _clean_display_name(name: object) -> str:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Display names must not be empty.")
    name = name.strip()
    name.encode("utf-8")
    return name


@dataclass(frozen=True)
class SavedRun:
    """A metadata snapshot returned by read_saved_run; treat metadata as read-only."""

    directory: Path
    metadata: dict
    _identity: _RunIdentity | None = field(default=None, repr=False)

    def check_current(self, *, reports: bool = False, directory_fd: int | None = None) -> None:
        """Check an imported snapshot without rereading or hashing its reports."""
        identity = self._identity
        if identity is None:
            return  # Explicitly constructed in-memory results have no import identity.
        try:
            current = self.directory.lstat()
            metadata_path = self.directory / "run.json"
            if directory_fd is not None:
                metadata = os.stat("run.json", dir_fd=directory_fd)
            elif sys.platform == "win32":
                # Windows pathname stat reports creation time in st_ctime_ns.
                # Match the descriptor change time captured when reading run.json.
                with metadata_path.open("rb") as stream:
                    metadata = os.fstat(stream.fileno())
            else:
                metadata = metadata_path.stat()
            valid = (stat.S_ISDIR(current.st_mode) and os.path.samestat(identity.directory, current)
                     and _same_metadata(identity.metadata, metadata))
            if directory_fd is not None:
                valid = valid and os.path.samestat(identity.directory, os.fstat(directory_fd))
            if reports:
                if identity.reports is None:
                    valid = valid and not self.reports_dir.exists() and not self.reports_dir.is_symlink()
                else:
                    valid = valid and os.path.samestat(identity.reports, self.reports_dir.stat())
        except OSError as error:
            raise OSError(_STALE_RUN) from error
        if not valid:
            raise OSError(_STALE_RUN)

    @property
    def run_id(self) -> str:
        return self.metadata["run_id"]

    @property
    def display_name(self) -> str:
        """Read optional appearance independently of scientific eligibility."""
        try:
            self.check_current()
            path = _appearance_path(self.directory)
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
            flags |= getattr(os, "O_NONBLOCK", 0)
            for _ in range(_APPEARANCE_ATTEMPTS):
                try:
                    before = path.lstat()
                    _check_appearance_file(before)
                    with open(path, "rb", opener=lambda name, _: os.open(name, flags)) as stream:
                        opened = os.fstat(stream.fileno())
                        _check_appearance_file(opened)
                        if not os.path.samestat(before, opened):
                            continue
                        raw = stream.read(APPEARANCE_LIMIT + 1)
                except _AppearanceReplaced:
                    continue
                self.check_current()
                if len(raw) > APPEARANCE_LIMIT:
                    return self.run_id
                data = json.loads(raw.decode("utf-8"))
                if isinstance(data, dict):
                    return _clean_display_name(data.get("display_name"))
                break
        except (OSError, ValueError, RecursionError):
            pass
        return self.run_id

    def save_display_name(self, name: str) -> None:
        """Replace only the appearance sidecar of a completed run."""
        if self.status != "completed":
            raise ValueError("Only completed runs can save a display name.")
        data = (json.dumps({"display_name": _clean_display_name(name)}, ensure_ascii=False) + "\n").encode("utf-8")
        if len(data) > APPEARANCE_LIMIT:
            raise ValueError("The display name is too long to save.")
        if self._identity is None:
            raise OSError(_STALE_RUN)
        self.check_current()
        path = _appearance_path(self.directory)
        directory_fd = None
        try:
            if _DIRECTORY_FD:
                flags = os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0)
                directory_fd = os.open(self.directory, flags)
                path = Path(path.name)
            self._publish_display_name(path, data, directory_fd)
        finally:
            if directory_fd is not None:
                os.close(directory_fd)

    def _publish_display_name(self, path: Path, data: bytes, directory_fd: int | None) -> None:
        self.check_current(directory_fd=directory_fd)
        pending = path.with_name(f".appearance-{uuid4().hex}")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        staged = None
        try:
            with os.fdopen(os.open(pending, flags, 0o600, dir_fd=directory_fd), "wb") as stream:
                staged = os.fstat(stream.fileno())
                stream.write(data)
            _writable_appearance(path, directory_fd)
            self.check_current(directory_fd=directory_fd)
            _appearance_path(self.directory)
            metadata = path.with_name("run.json")
            read_flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
            with os.fdopen(os.open(metadata, read_flags, dir_fd=directory_fd), "rb") as stream:
                identity = self._identity
                if (not _same_metadata(identity.metadata, os.fstat(stream.fileno()))
                        or sha256(stream.read(identity.metadata.st_size + 1)).digest() != identity.metadata_digest):
                    raise OSError(_STALE_RUN)
            self.check_current(directory_fd=directory_fd)
            os.replace(pending, path, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
        except OSError as error:
            if staged is not None:
                try:
                    # The pathname fallback must not remove a replacement's file.
                    current = os.stat(pending, dir_fd=directory_fd, follow_symlinks=False)
                    if os.path.samestat(staged, current):
                        os.unlink(pending, dir_fd=directory_fd)
                    else:
                        raise OSError(f"The temporary appearance path changed: {pending}")
                except FileNotFoundError:
                    if directory_fd is None:
                        raise OSError(f"{error} | The temporary appearance file may remain in the moved "
                                      f"directory: {pending.name}") from error
                except OSError as cleanup:
                    raise OSError(f"{error} | Temporary appearance cleanup failed: {cleanup}") from error
            raise

    @property
    def created_at(self) -> str:
        return self.metadata["created_at"]

    @property
    def status(self) -> str:
        return self.metadata["status"]

    @property
    def parameters(self) -> dict:
        selections = self.metadata.get("parameter_selections")
        return selections if isinstance(selections, dict) else self.metadata["parameters"]

    @property
    def reports_dir(self) -> Path:
        return self.directory / "reports"


def read_saved_run(directory: Path, *, include_report_candidates: bool = False) -> SavedRun | None:
    """Return an eligible run, or None for missing, invalid, or unusable data.

    By default eligibility checks completed status and the summary report only.
    Active import can opt in to candidates for asynchronous admission;
    no CSV schemas or scientific metrics are inferred. Paths come from the
    persistent layout, never from metadata or directory-name timestamps.
    """
    try:
        if directory.is_symlink() or not directory.is_dir():
            return None
        directory = directory.resolve()
        directory_info = directory.lstat()
        metadata_path = directory / "run.json"
        summary = directory / "reports" / "summary.txt"
        if not all(path.resolve().is_relative_to(directory) for path in (metadata_path, summary.parent)):
            return None
        if not metadata_path.is_file():
            return None
        with metadata_path.open("rb") as stream:
            metadata_info = os.fstat(stream.fileno())
            raw_metadata = stream.read()
        metadata = json.loads(raw_metadata.decode("utf-8"))
        if not isinstance(metadata, dict) or metadata.get("status") != "completed":
            return None
        if not isinstance(metadata.get("run_id"), str) or not metadata["run_id"].strip():
            return None
        if not isinstance(metadata.get("created_at"), str):
            return None
        datetime.fromisoformat(metadata["created_at"])
        if not isinstance(metadata.get("parameters"), dict):
            return None
        if not include_report_candidates:
            if not summary.resolve().is_relative_to(directory) or not summary.is_file():
                return None
            with summary.open("rb") as report:
                if not report.read(1):
                    return None
        try:
            reports_info = summary.parent.stat()
        except FileNotFoundError:
            if not include_report_candidates or summary.parent.is_symlink():
                return None
            reports_info = None
        identity = _RunIdentity(directory_info, metadata_info, reports_info, sha256(raw_metadata).digest())
        run = SavedRun(directory, metadata, identity)
        run.check_current(reports=True)
        return run
    except (OSError, ValueError, UnicodeError, RecursionError):
        # One unreadable or partially written run must not hide its neighbours.
        return None


def discover_saved_runs(results_dir: Path | None = None, *, include_report_candidates: bool = False) -> list[SavedRun]:
    """List eligible immediate children, without recursively scanning or writing runs.

    Uses the existing Documents/results resolver. Errors accessing the results
    root propagate to the caller; individual invalid runs are skipped.
    """
    from monet_gui.application.run_workspace import resolve_results_directory

    directory = resolve_results_directory(results_dir)
    try:
        children = sorted(directory.iterdir(), key=lambda path: path.name)
    except FileNotFoundError:
        return []
    runs = []
    for child in children:
        run = read_saved_run(child, include_report_candidates=include_report_candidates)
        if run is not None:
            runs.append(run)
    return runs
