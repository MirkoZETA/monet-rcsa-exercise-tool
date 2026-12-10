import json
import sys
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QStandardPaths


def resolve_results_directory(directory: Path | None = None) -> Path:
    if directory is None:
        documents = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DocumentsLocation
        )
        if not documents:
            raise ValueError("The operating system Documents location is unavailable.")
        directory = Path(documents) / "MONet GUI" / "results"

    if not directory.is_absolute():
        raise ValueError("The results directory must be an absolute path.")

    directory = directory.resolve()
    source = Path(__file__).resolve()
    protected = [source.parents[1], Path(sys.prefix).resolve()]
    if getattr(sys, "frozen", False):
        protected.append(Path(sys.executable).resolve().parent)
    protected.extend(
        parent for parent in source.parents
        if (parent / ".git").exists() or (parent / "pyproject.toml").is_file()
    )
    if any(directory.is_relative_to(parent) for parent in protected):
        raise ValueError("Results must be outside the project and application installation.")
    if any(character in str(directory) for character in (",", "\n", "\r")):
        raise ValueError("Unsupported character in Docker mount path.")

    return directory


def ensure_results_directory(directory: Path | None = None) -> Path:
    directory = resolve_results_directory(directory)
    directory.mkdir(parents=True, exist_ok=True)
    return directory


class WorkspacePreparationError(OSError):
    def __init__(self, root, error):
        super().__init__(str(error))
        self.workspace_root = root


class RunWorkspace:
    """A permanent run directory. Its lifetime is independent of this object."""

    def __init__(
        self,
        results_dir: Path,
        simulator_arguments: list[str],
        backend_image: str,
        *,
        parameters: dict[str, str],
        parameter_selections: dict[str, object],
        contract_provenance: dict | None = None,
    ) -> None:
        created_at = datetime.now().astimezone()
        base_name = created_at.strftime("run%d%m%y_%H%M%S")
        index = 1
        while True:
            name = base_name if index == 1 else f"{base_name}_{index:02d}"
            self.root = results_dir / name
            try:
                self.root.mkdir()
                break
            except FileExistsError:
                index += 1

        self.reports_dir = self.root / "reports"
        self.logs_dir = self.root / "logs"
        self.metadata = {
            "run_id": self.root.name,
            "created_at": created_at.isoformat(),
            "simulator_arguments": simulator_arguments.copy(),
            "parameters": parameters.copy(),
            "parameter_selections": parameter_selections.copy(),
            "backend_image": backend_image,
            "backend_image_id": None,
            "status": "checking",
            "result_message": "Checking Docker...",
        }
        if contract_provenance is not None:
            self.metadata["contract_provenance"] = contract_provenance.copy()
        try:
            self.update_metadata()
            self.logs_dir.mkdir()
        except OSError as error:
            raise WorkspacePreparationError(self.root, error) from error

    def update_metadata(self, **changes) -> None:
        self.metadata.update(changes)
        # Replace atomically so an interrupted update leaves readable metadata.
        pending = self.root / "run.json.tmp"
        pending.write_text(
            json.dumps(self.metadata, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        pending.replace(self.root / "run.json")
