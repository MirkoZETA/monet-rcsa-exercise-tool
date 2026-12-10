import os
import re
import sys
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from PyQt6.QtCore import QCoreApplication, QObject, QProcess, QThread, QTimer, pyqtSignal, pyqtSlot

from monet_gui.contract_storage import load_active_contract
from monet_gui.application.result_reader import InvalidReport, ResultReader, ResultReadError
from monet_gui.application.run_workspace import RunWorkspace, ensure_results_directory
from monet_gui.application.simulation_config import build_simulator_arguments, parameter_argument
from monet_gui.docker.docker_service import DockerService
from monet_gui.backend_contract import BackendContract

CONTAINER_ID = re.compile(r"[0-9a-f]{64}")
OWNER_LABEL = "org.monet-gui.simulation"


class _CompletedOutputCheck(QThread):
    """Scan report structure off the GUI thread before publishing completion."""

    def __init__(self, reports_dir, contract, parent):
        super().__init__(parent)
        self.reports_dir = reports_dir
        self.contract = contract
        self.result = (False, "Report validation did not complete.")
        self.invalid_report = None

    def run(self):
        try:
            reader = ResultReader(self.reports_dir)
            if not reader.reports_dir.is_relative_to(self.reports_dir.parent.resolve()):
                raise ResultReadError("Reports directory escapes the run workspace.")
            issues = reader.completed_output_errors(self.contract)
            if issues:
                confirmed = [str(error) for error in issues if isinstance(error, InvalidReport)]
                if confirmed:
                    self.invalid_report = "\n".join(confirmed)[:900]
                self.result = (False, "Exit code: 0 | Reports could not be read: " + " | ".join(map(str, issues)))
                return
            file_count = sum(path.is_file() for path in reader.reports_dir.rglob("*"))
            self.result = (True, f"Exit code: 0 | Files: {file_count} | Summary found: True")
        except (OSError, ResultReadError, RuntimeError) as error:
            self.result = (False, f"Exit code: 0 | Reports could not be read: {error}")


class SimulatorRunner(QObject):

    phase_changed = pyqtSignal(str)
    status_changed = pyqtSignal(str)
    log_received = pyqtSignal(str, str)
    run_finished = pyqtSignal(bool, str)

    def __init__(self, parent=None, results_dir: Path | None = None,
                 *, contract: BackendContract | None = None):
        super().__init__(parent)
        self.invalid_report = None

        self.results_dir = results_dir
        self.contract = contract if contract is not None else load_active_contract()
        self.docker_service = DockerService(self.contract, self)
        self.docker_service.progress_received.connect(self.status_changed.emit)
        self.workspace: RunWorkspace | None = None
        self.workspace_root: Path | None = None
        self._terminal_emitted = False
        self._finishing = False
        self._output_check = None

        self._process = QProcess(self)
        self._state = "idle"
        self._cancel_requested = False
        self.cancelled = False
        self._container_id = None
        self._container_name = None
        self._docker_options = []
        self._attach_pending = False
        self._cleanup_message = ""
        self._cleanup_error = ""

        self._control = QProcess(self)
        self._control_callback = None
        self._control_timed_out = False
        self._control.finished.connect(self._on_control_finished)
        self._control.errorOccurred.connect(self._on_control_error)
        self._control_timeout = QTimer(self, singleShot=True, interval=30_000)
        self._control_timeout.timeout.connect(self._timeout_control)
        self._drain_timeout = QTimer(self, singleShot=True, interval=5_000)
        self._drain_timeout.timeout.connect(self._timeout_attachment)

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

    @property
    def can_cancel(self) -> bool:
        return (not self._cancel_requested
                and self._state in {"preparing", "checking", "creating", "running"})

    @property
    def is_settled(self) -> bool:
        return (self._process.state() == QProcess.ProcessState.NotRunning
                and self._control.state() == QProcess.ProcessState.NotRunning
                and self.docker_service.is_settled
                and self._output_check is None)

    def request_cancel(self) -> bool:
        if not self.can_cancel:
            return False
        self._cancel_requested = True
        if self._state == "checking":
            self.docker_service.cancel_check()
        QTimer.singleShot(0, self._advance_cancellation)
        return True

    def _advance_cancellation(self) -> None:
        if not self._cancel_requested:
            return
        if self._state in {"preparing", "checking"}:
            if self.docker_service.is_settled:
                self._finish(False, "Simulation cancelled before container creation.", cancelled=True)
            else:
                self.docker_service.cancel_check()
                QTimer.singleShot(20, self._advance_cancellation)
        elif self._state == "running":
            self._remove_container("Simulation cancelled.")
        # A create already in flight must settle and yield an ID before removal.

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

        self.invalid_report = None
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
        self._cancel_requested = False
        self.cancelled = False
        self._container_id = None
        self._container_name = None
        self._docker_options = []
        self._attach_pending = False
        self.last_image_id = None
        self._log_error = None
        self.last_simulator_arguments = simulator_arguments
        self._state = "preparing"
        self.phase_changed.emit("Preparation")
        if self._state != "preparing" or self._cancel_requested:
            return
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
        if self._state == "checking" and not self._cancel_requested:
            self.status_changed.emit("Checking Docker...")
            if self._state == "checking" and not self._cancel_requested:
                self.docker_service.check_docker()

    def _on_docker_checked(self, success: bool, message: str) -> None:
        if self._state != "checking" or self._cancel_requested:
            return

        image_id = self.docker_service.image_id
        if not success or not image_id:
            self._finish(False, f"Docker check failed: {message}")
            return

        self.last_image_id = image_id
        self._container_name = f"monet-gui-{uuid4().hex}"
        try:
            self.workspace.update_metadata(
                backend_image_id=image_id,
                docker_container_name=self._container_name,
                status="checking",
                result_message="Preparing simulation container...",
            )
            self._stdout_file = (self.workspace.logs_dir / "stdout.raw").open("wb")
            self._stderr_file = (self.workspace.logs_dir / "stderr.raw").open("wb")
        except OSError as error:
            self._finish(False, f"Run preparation failed: {error}")
            return

        self._state = "creating"
        # Pin the selected Docker context across create, attach and cleanup. An
        # explicit DOCKER_HOST already fixes the endpoint in the inherited environment.
        if os.environ.get("DOCKER_HOST") and not os.environ.get("DOCKER_CONTEXT"):
            self._create_container()
        else:
            self._start_control(["context", "show"], self._on_context)

    def _on_context(self, success, output, error) -> None:
        if self._cancel_requested:
            self._finish(False, "Simulation cancelled before container creation.", cancelled=True)
        elif not success or not output or any(character.isspace() for character in output):
            self._finish(False, f"Could not resolve Docker context: {error or output or 'empty context'}")
        else:
            self._docker_options = ["--context", output]
            self._create_container()

    def _create_container(self) -> None:
        arguments = [
            "container", "create", "--rm", "--pull=never", "--network=none",
            "--name", self._container_name, "--label", f"{OWNER_LABEL}={self._container_name}",
        ]
        # The Linux image accepts a numeric user; keep reports host-owned.
        # Windows Docker Desktop manages bind-mount permissions itself.
        if sys.platform == "linux":
            arguments.extend(["--user", f"{os.getuid()}:{os.getgid()}"])
        arguments.extend([
            "--mount",
            f"type=bind,source={self.workspace.root},target=/results",
            self.last_image_id,
            *self.last_simulator_arguments,
        ])
        self._start_control(arguments, self._on_created)

    def _on_created(self, success, output, error) -> None:
        if not success or not CONTAINER_ID.fullmatch(output):
            self._cleanup_message = f"Docker container creation failed: {error or 'no valid container ID returned'}"
            self._start_control(
                ["container", "ls", "--all", "--no-trunc", "--format", "{{.ID}}",
                 "--filter", f"label={OWNER_LABEL}={self._container_name}"], self._on_create_lookup,
            )
            return

        self._container_id = output
        try:
            self.workspace.update_metadata(
                docker_container_id=output,
                docker_context=self._docker_options[-1] if self._docker_options else None,
                status="running",
                result_message="Simulation running...",
            )
        except OSError as error:
            self._remove_container(f"Run preparation failed: {error}", failed=True)
            return

        if self._cancel_requested:
            self._remove_container("Simulation cancelled before execution.")
            return

        self._state = "running"
        self.phase_changed.emit("Execution")
        if self._state == "running" and not self._cancel_requested:
            self.status_changed.emit("Simulation running...")
            if self._state == "running" and not self._cancel_requested:
                self._attach_pending = True
                self._process.start("docker", [*self._docker_options, "container", "start", "--attach", output])

    def _on_create_lookup(self, success, output, error) -> None:
        if success and CONTAINER_ID.fullmatch(output):
            self._container_id = output
            self._remove_container(self._cleanup_message, failed=True)
        else:
            detail = error or ("no owned container found" if not output else "ownership is ambiguous")
            self._finish(False, f"{self._cleanup_message} | Cleanup could not be confirmed for "
                         f"{self._container_name}: {detail}.")

    def _start_control(self, arguments, callback) -> None:
        self._control_callback = callback
        self._control_timed_out = False
        self._control_timeout.start()
        self._control.start("docker", [*self._docker_options, *arguments])

    def _timeout_control(self) -> None:
        self._control_timed_out = True
        self._control.kill()

    def _on_control_error(self, error) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._complete_control(False, "", self._control.errorString())

    def _on_control_finished(self, exit_code, exit_status) -> None:
        self._control_timeout.stop()
        output = bytes(self._control.readAllStandardOutput()).decode("utf-8", errors="replace").strip()
        stderr = bytes(self._control.readAllStandardError())
        error = stderr.decode("utf-8", errors="replace").strip()
        success = (not self._control_timed_out and exit_code == 0
                   and exit_status == QProcess.ExitStatus.NormalExit)
        self._capture_log("stderr", stderr, self._stderr_file)
        if not success and not error:
            error = f"Docker exited with code {exit_code}."
        if self._control_timed_out:
            error = f"Docker operation timed out. {error}"
        self._complete_control(success, output, error)

    def _complete_control(self, success, output, error) -> None:
        self._control_timeout.stop()
        callback, self._control_callback = self._control_callback, None
        if callback is not None:
            callback(success, output, error)

    def _remove_container(self, message, *, failed=False) -> None:
        self._state = "cleaning"
        self._cleanup_message = message
        self._cleanup_error = ""
        if failed:
            self._cancel_requested = False
        self._start_control(["container", "rm", "--force", self._container_id], self._on_removed)

    def _on_removed(self, success, _output, error) -> None:
        if success or self._container_missing(error):
            self._settle_attachment()
        else:
            self._cleanup_error = f"Removal of container {self._container_id} failed: {error}"
            self._start_control(["container", "inspect", "--format", "{{.Id}}", self._container_id],
                                self._confirm_removal)

    def _container_missing(self, error):
        missing = (f"no such container: {self._container_id}", f"no such object: {self._container_id}")
        return any(line.casefold().rstrip().endswith(missing) for line in error.splitlines())

    def _confirm_removal(self, success, _output, error) -> None:
        if not success and self._container_missing(error):
            self._cleanup_message += f" | {self._cleanup_error} | Docker confirmed the container is absent."
            self._cleanup_error = ""
        else:
            detail = "Docker still lists the container." if success else error
            self._cleanup_error += f" | Cleanup could not be confirmed: {detail}"
        self._settle_attachment()

    def _settle_attachment(self) -> None:
        if not self._attach_pending:
            self._finish_cleanup()
        else:
            # Keep draining attached output while the CLI observes removal.
            self._drain_timeout.start()
            if self._cleanup_error:
                self._process.kill()

    def _timeout_attachment(self) -> None:
        self._cleanup_message += " | Docker attachment did not close in time. Final output may be incomplete."
        self._process.kill()

    def _finish_cleanup(self) -> None:
        self._drain_timeout.stop()
        message = self._cleanup_message
        if self._cleanup_error:
            message += f" | {self._cleanup_error}"
        self._finish(False, message, cancelled=self._cancel_requested and not self._cleanup_error)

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
        self._attach_pending = False
        if self._state == "cleaning":
            self._read_stdout()
            self._read_stderr()
            if self._control_callback is None:
                self._finish_cleanup()
            return
        if self._state != "running":
            return

        # Completion claims this run before emitting any reentrant Qt signals.
        self._state = "settling"
        self._read_stdout()
        self._read_stderr()
        if self._cancel_requested:
            self._remove_container("Simulation cancelled.")
            return
        self.phase_changed.emit("Finalization")

        if exit_status == QProcess.ExitStatus.NormalExit and exit_code == 0:
            self._check_completed_output()
            return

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
            message = f"Reports could not be read: {error}"
            self._remove_container(f"Docker exited with code {exit_code} | {message}", failed=True)
            return

        message = (
            f"Exit code: {exit_code} | "
            f"Files: {file_count} | "
            f"Summary found: {summary_exists}"
        )
        self._remove_container(message, failed=True)

    def _check_completed_output(self):
        check = _CompletedOutputCheck(self.workspace.reports_dir, self.contract, self)
        self._output_check = check
        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(check.wait)
        check.finished.connect(self._output_checked)
        check.start()

    @pyqtSlot()
    def _output_checked(self):
        check = self._output_check
        self._output_check = None
        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.disconnect(check.wait)
        check.deleteLater()
        self.invalid_report = check.invalid_report
        self._finish(*check.result)

    def _on_process_error(self, error) -> None:
        if error != QProcess.ProcessError.FailedToStart:
            return
        self._attach_pending = False
        if self._state == "cleaning" and self._control_callback is None:
            self._finish_cleanup()
        elif self._state == "running":
            self._remove_container(f"Docker could not start: {self._process.errorString()}", failed=True)

    def _finish(self, success: bool, message: str, *, cancelled: bool = False) -> None:
        if self._terminal_emitted or self._finishing:
            return
        self._finishing = True
        self._state = "finalizing"
        self.phase_changed.emit("Finalization")
        if self._log_error is not None:
            success = False
            self.invalid_report = None
            message += f" | {self._log_error}"

        for attribute in ("_stdout_file", "_stderr_file"):
            file = getattr(self, attribute)
            if file is not None:
                try:
                    file.close()
                except OSError as error:
                    success = False
                    self.invalid_report = None
                    message += f" | Log close failed: {error}"
                finally:
                    setattr(self, attribute, None)

        if self.workspace is not None:
            try:
                self.workspace.update_metadata(
                    status="cancelled" if cancelled else "completed" if success else "failed",
                    finished_at=datetime.now().astimezone().isoformat(),
                    result_message=message,
                )
            except OSError as error:
                success = False
                cancelled = False
                self.invalid_report = None
                message += f" | Metadata update failed: {error}"

        self.cancelled = cancelled
        self._terminal_emitted = True
        self.status_changed.emit("Cancelled" if cancelled else "Finished" if success else "Failed")
        self._state = "idle"
        self._finishing = False
        self.run_finished.emit(success, message)
