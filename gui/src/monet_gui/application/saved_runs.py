"""Read-only discovery of completed runs in the persistent results directory."""

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True)
class SavedRun:
    """A metadata snapshot returned by read_saved_run; treat metadata as read-only."""

    directory: Path
    metadata: dict

    @property
    def run_id(self) -> str:
        return self.metadata["run_id"]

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


def read_saved_run(directory: Path) -> SavedRun | None:
    """Return an eligible run, or None for missing, invalid, or unusable data.

    Eligibility checks the existing completed status and summary report only;
    no CSV schemas or scientific metrics are inferred. Paths come from the
    persistent layout, never from metadata or directory-name timestamps.
    """
    try:
        if directory.is_symlink() or not directory.is_dir():
            return None
        directory = directory.resolve()
        metadata_path = directory / "run.json"
        summary = directory / "reports" / "summary.txt"
        if not all(path.resolve().is_relative_to(directory) for path in (metadata_path, summary)):
            return None
        if not metadata_path.is_file():
            return None
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if not isinstance(metadata, dict) or metadata.get("status") != "completed":
            return None
        if not isinstance(metadata.get("run_id"), str) or not metadata["run_id"].strip():
            return None
        if not isinstance(metadata.get("created_at"), str):
            return None
        datetime.fromisoformat(metadata["created_at"])
        if not isinstance(metadata.get("parameters"), dict) or not summary.is_file():
            return None
        with summary.open("rb") as report:
            if not report.read(1):
                return None
        return SavedRun(directory, metadata)
    except (OSError, ValueError, UnicodeError, RecursionError):
        # One unreadable or partially written run must not hide its neighbours.
        return None


def discover_saved_runs(results_dir: Path | None = None) -> list[SavedRun]:
    """List eligible immediate children, without recursively scanning or writing runs.

    Uses the existing Documents/results resolver. Errors accessing the results
    root propagate to the caller; individual invalid runs are skipped.
    """
    from monet_gui.application.run_workspace import ensure_results_directory

    directory = ensure_results_directory(results_dir)
    runs = []
    for child in sorted(directory.iterdir(), key=lambda path: path.name):
        run = read_saved_run(child)
        if run is not None:
            runs.append(run)
    return runs
