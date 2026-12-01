import os
import sys
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from PyQt6.QtCore import QObject, QProcess, pyqtSignal

from monet_gui.contract_storage import load_active_contract
from monet_gui.application.run_workspace import RunWorkspace, ensure_results_directory
from monet_gui.application.simulation_config import build_simulator_arguments, parameter_argument
from monet_gui.docker.docker_service import DockerService
from monet_gui.backend_contract import BackendContract, load_contract, local_contract_path


class SimulatorRunner(QObject):

    phase_changed = pyqtSignal(str)
    status_changed = pyqtSignal(str)
    log_received = pyqtSignal(str, str)
    run_finished = pyqtSignal(bool, str)

    def __init__(self, parent=None, results_dir: Path | None = None,
                 *, contract: BackendContract | None = None):
        super().__init__(parent)

        self.results_dir = results_dir
        self.contract = contract if contract is not None else load_active_contract()
        self.docker_service = DockerService(self.contract, self)
        self.docker_service.progress_received.connect(self.status_changed.emit)
        self.workspace: RunWorkspace | None = None
        self.workspace_root: Path | None = None
        self._terminal_emitted = False
        self._finishing = False

        self._process = QProcess(self)
        self._state = "idle"

        self._stdout_file = None
        self._stderr_file = None
        self._log_error: str | None = None

        self.last_simulator_arguments: list[str] = []

        self.last_image_id: str | None = None

        self.docker_service.check_finished.connect(
            self._on_docker_checked
        )
        self._process.readyReadStandardOutput.connect(
            self._read_stdout
        )
        self._process.readyReadStandardError.connect(
            self._read_stderr
        )
        self._process.finished.connect(
            self._on_process_finished
        )
        self._process.errorOccurred.connect(
            self._on_process_error
        )

    def prepare_storage(self) -> Path:
        self.results_dir = ensure_results_directory(self.results_dir)
        return self.results_dir

    def start_smoke_test(
        self,
        selections: dict[str, object] | None = None,
        *,
        runtime_paths: dict[str, str] | None = None,
    ) -> None:
        """Start a run using GUI-facing selections or contract defaults.

        Only trusted application code may supply additional runtime paths.
        The current output folder remains fixed to match the reports mount.
        Configuration errors emit run_finished(False, ...) without creating a
        workspace, checking Docker, or changing metadata of any previous run.
        """
        if self._state != "idle":
            raise RuntimeError("A simulation is already active.")

        try:
            if runtime_paths is not None and not isinstance(runtime_paths, dict):
                raise ValueError("runtime_paths must be a dictionary.")
            managed_paths = {"output_folder": "/results/reports", **(runtime_paths or {})}
            if managed_paths["output_folder"] != "/results/reports":
                raise ValueError("The application-managed output_folder must remain /results/reports.")
            simulator_arguments = build_simulator_arguments(
                self.contract, selections, runtime_paths=managed_paths,
            )
            resolved_selections = {**self.contract.defaults, **(selections or {})}
            parameters = {
                parameter["id"]: parameter_argument(parameter, managed_paths[parameter["id"]] if parameter["type"]=="runtime_path" else resolved_selections[parameter["id"]])
                for parameter in self.contract.parameters if parameter["type"]=="runtime_path" or parameter["id"] in resolved_selections
            }
        except ValueError as error:
            self.status_changed.emit("Invalid simulation configuration")
            self.run_finished.emit(False, f"Invalid simulation configuration; no run created: {error}")
            return

        self.workspace = None
        self.workspace_root = None
        self._terminal_emitted = False
        self.last_image_id = None
        self._log_error = None
        self.last_simulator_arguments = simulator_arguments
        self._state = "preparing"
        self.phase_changed.emit("Preparation")
        try:
            self.workspace = RunWorkspace(
                self.prepare_storage(), self.last_simulator_arguments, self.docker_service.image,
                parameters=parameters, parameter_selections=resolved_selections,
                contract_provenance={'schema_version':self.contract.schema_version,
                                     'revision':self.contract.revision,
                                     'backend':self.contract.data['backend'],
                                     'topologies':{p['id']:resolved_selections[p['id']] for p in self.contract.parameters
                                                   if p.get('resource_ref')=='topologies' and p['id'] in resolved_selections}},
            )
        except (OSError, ValueError) as error:
            self.workspace_root = getattr(error, "workspace_root", None)
            self._finish(False, f"Results directory preparation failed: {error}")
            return

        self.workspace_root = self.workspace.root
        self._state = "checking"
        self.phase_changed.emit("Runtime checks")
        self.status_changed.emit("Checking Docker...")
        self.docker_service.check_docker()

    def _on_docker_checked(self, success: bool, message: str) -> None:
        if self._state != "checking":
            return

        image_id = self.docker_service.image_id
        if not success or not image_id:
            self._finish(False, f"Docker check failed: {message}")
            return

        self.last_image_id = image_id
        try:
            self.workspace.update_metadata(
                backend_image_id=image_id,
                status="running",
                result_message="Simulation running...",
            )
            self._stdout_file = (self.workspace.logs_dir / "stdout.raw").open("wb")
            self._stderr_file = (self.workspace.logs_dir / "stderr.raw").open("wb")
        except OSError as error:
            self._finish(False, f"Run preparation failed: {error}")
            return

        arguments = [
            "run", "--rm", "--pull=never", "--network=none",
            "--name", f"monet-gui-{uuid4().hex[:12]}",
        ]
        # The Linux image accepts a numeric user; keep reports host-owned.
        # Windows Docker Desktop manages bind-mount permissions itself.
        if sys.platform == "linux":
            arguments.extend(["--user", f"{os.getuid()}:{os.getgid()}"])
        arguments.extend([
            "--mount",
            f"type=bind,source={self.workspace.root},target=/results",
            image_id,
            *self.last_simulator_arguments,
        ])

        self._state = "running"
        self.phase_changed.emit("Execution")
        self.status_changed.emit("Simulation running...")
        self._process.start("docker", arguments)

    def _read_stdout(self) -> None:
        data = bytes(self._process.readAllStandardOutput())
        self._capture_log("stdout", data, self._stdout_file)

    def _read_stderr(self) -> None:
        data = bytes(self._process.readAllStandardError())
        self._capture_log("stderr", data, self._stderr_file)

    def _capture_log(self, stream: str, data: bytes, file) -> None:
        if not data:
            return
        if file is not None and self._log_error is None:
            try:
                file.write(data)
            except OSError as error:
                # Keep draining the process and protect closing until it finishes.
                self._log_error = f"{stream} log write failed: {error}"
        self.log_received.emit(stream, data.decode("utf-8", errors="replace"))

    def _on_process_finished(
        self, exit_code, exit_status
    ) -> None:
        if self._state != "running":
            return

        self.phase_changed.emit("Finalization")
        self._read_stdout()
        self._read_stderr()

        process_ok = (
            exit_status == QProcess.ExitStatus.NormalExit
            and exit_code == 0
        )

        try:
            summary = self.workspace.reports_dir / "summary.txt"
            summary_exists = summary.is_file()
            # Read as the GUI user, rather than assuming existence means access.
            if summary_exists:
                with summary.open("rb") as report:
                    summary_exists = bool(report.read(1))
            file_count = sum(
                1 for path in self.workspace.reports_dir.rglob("*")
                if path.is_file()
            )
        except OSError as error:
            self._finish(False, f"Reports could not be read: {error}")
            return

        message = (
            f"Exit code: {exit_code} | "
            f"Files: {file_count} | "
            f"Summary found: {summary_exists}"
        )
        self._finish(process_ok and summary_exists, message)

    def _on_process_error(self, error) -> None:
        if (
            self._state == "running"
            and error == QProcess.ProcessError.FailedToStart
        ):
            self._finish(
                False,
                f"Docker could not start: "
                f"{self._process.errorString()}"
            )

    def _finish(self, success: bool, message: str) -> None:
        if self._terminal_emitted or self._finishing:
            return
        self._finishing = True
        self._state = "finalizing"
        self.phase_changed.emit("Finalization")
        if self._log_error is not None:
            success = False
            message += f" | {self._log_error}"

        for attribute in ("_stdout_file", "_stderr_file"):
            file = getattr(self, attribute)
            if file is not None:
                try:
                    file.close()
                except OSError as error:
                    success = False
                    message += f" | Log close failed: {error}"
                finally:
                    setattr(self, attribute, None)

        if self.workspace is not None:
            try:
                self.workspace.update_metadata(
                    status="completed" if success else "failed",
                    finished_at=datetime.now().astimezone().isoformat(),
                    result_message=message,
                )
            except OSError as error:
                success = False
                message += f" | Metadata update failed: {error}"

        self._terminal_emitted = True
        self.status_changed.emit("Finished" if success else "Failed")
        self._state = "idle"
        self._finishing = False
        self.run_finished.emit(success, message)
