import re

from PyQt6.QtCore import QObject, QProcess, QTimer, pyqtSignal

from monet_gui.backend_contract import BackendContract


class DockerService(QObject):

    stage_started = pyqtSignal(str)
    stage_finished = pyqtSignal(str, bool, str)
    check_finished = pyqtSignal(bool, str)
    progress_received = pyqtSignal(str)

    def __init__(self, contract: BackendContract, parent=None):
        super().__init__(parent)

        self.image = contract.docker_image
        self.image_id: str | None = None
        self._pulled = False
        self._allow_pull = True
        self._pull_details = ""

        self._process = QProcess(self)
        self._stage = None
        self._timed_out = False

        self._timeout = QTimer(self)
        self._timeout.setSingleShot(True)
        self._timeout.timeout.connect(self._on_timeout)

        self._process.readyReadStandardOutput.connect(self._read_pull_progress)
        self._process.readyReadStandardError.connect(self._read_pull_progress)
        self._process.finished.connect(self._on_finished)
        self._process.errorOccurred.connect(self._on_error)

    @property
    def is_checking(self) -> bool:
        return self._stage is not None

    @property
    def is_settled(self) -> bool:
        return not self.is_checking and self._process.state() == QProcess.ProcessState.NotRunning

    def check_docker(self, *, allow_pull: bool = True) -> None:
        if self._stage is not None:
            return

        self._allow_pull = allow_pull
        self.image_id = None
        self._pulled = False
        self._pull_details = ""
        self._start_stage("cli", ["--version"])

    def _start_stage(self, stage: str, arguments: list[str]) -> None:
        self._stage = stage
        self._timed_out = False

        self.stage_started.emit(stage)
        if self._stage != stage:
            return

        timeout_ms = 600_000 if stage == "pull" else (10_000 if stage == "cli" else 30_000)

        self._timeout.start(timeout_ms)
        self._process.start("docker", arguments)

    def _on_finished(self, exit_code, exit_status) -> None:
        if self._stage is None:
            return

        self._timeout.stop()

        if self._timed_out:
            self._fail(
                f"Docker {self._stage} check timed out."
            )
            return

        if self._stage == "pull":
            self._read_pull_progress()
            if self._stage is None:
                return

        output = bytes(
            self._process.readAllStandardOutput()
        ).decode("utf-8", errors="replace").strip()

        error = bytes(
            self._process.readAllStandardError()
        ).decode("utf-8", errors="replace").strip()

        success = (
            exit_status == QProcess.ExitStatus.NormalExit
            and exit_code == 0
        )

        if not success:
            if (
                self._stage == "image"
                and not self._pulled
                and any(text in (error + output).lower()
                        for text in ("no such image", "no such object"))
            ):
                if not self._allow_pull:
                    self._fail("Simulator image is unavailable locally; automatic download is disabled.")
                    return
                self._pulled = True
                self._start_stage("pull", ["pull", self.image])
            else:
                self._fail(
                    error or output
                    or (self._pull_details if self._stage == "pull" else "")
                    or f"Docker {self._stage} failed with exit code {exit_code}."
                )
            return

        if self._stage == "cli":
            self.stage_finished.emit("cli", True, output)
            if self._stage is None:
                return
            self._start_stage(
                "engine",
                ["info", "--format", "{{.OSType}}"]
            )
            return

        if self._stage == "engine":
            if output.lower() != "linux":
                self._fail(
                    f"Linux engine required. Detected: {output}"
                )
                return

            self.stage_finished.emit(
                "engine", True, "Linux engine available"
            )
            if self._stage is None:
                return

            self._inspect_image()
            return

        if self._stage == "pull":
            self.stage_finished.emit("pull", True, "Download complete; verifying image...")
            if self._stage is None:
                return
            self._inspect_image()
            return

        if self._stage == "image":
            fields = output.split("|")

            if len(fields) != 3:
                self._fail("Unexpected image metadata format.")
                return

            image_id, os_name, architecture = fields

            if (
                re.fullmatch(r"sha256:[a-f0-9]{64}", image_id) is None
                or os_name.lower() != "linux"
                or not architecture
            ):
                self._fail("Invalid simulator image metadata.")
                return

            self.image_id = image_id

            self.stage_finished.emit(
                "image",
                True,
                f"{os_name}/{architecture}, "
                f"ID: {image_id[:19]}...",
            )
            if self._stage is None:
                return

            self._finish(
                True,
                "Simulator environment ready."
            )
            return


    def _inspect_image(self) -> None:
        self._start_stage("image", [
            "image", "inspect", "--format",
            "{{.Id}}|{{.Os}}|{{.Architecture}}", self.image,
        ])

    def _read_pull_progress(self) -> None:
        if self._stage != "pull":
            return
        for data in (self._process.readAllStandardOutput(),
                     self._process.readAllStandardError()):
            message = bytes(data).decode("utf-8", errors="replace")
            if message:
                self._pull_details = (self._pull_details + message)[-8192:]
                self.progress_received.emit(message[-2000:])

    def _on_error(self, error) -> None:
        if (
            self._stage is not None
            and error == QProcess.ProcessError.FailedToStart
        ):
            self._fail("Docker CLI could not be started.")

    def _fail(self, message: str) -> None:
        if self._stage is None:
            return

        self.stage_finished.emit(self._stage, False, message)
        if self._stage is not None:
            self._finish(False, message)

    def _finish(self, success: bool, message: str) -> None:
        self._timeout.stop()
        self._stage = None
        self.check_finished.emit(success, message)

    def _on_timeout(self) -> None:
        if self._stage is None:
            return

        if self._process.state() == QProcess.ProcessState.NotRunning:
            return

        self._timed_out = True
        self._process.kill()

    def cancel_check(self) -> None:
        """Stop a startup operation without reporting an interrupted pull as success."""
        self._stage = None
        self._timeout.stop()
        if self._process.state() != QProcess.ProcessState.NotRunning:
            self._process.kill()

    def shutdown(self) -> None:
        """Application-exit cleanup only; normal checks remain asynchronous."""
        self.cancel_check()
        if self._process.state() != QProcess.ProcessState.NotRunning:
            self._process.waitForFinished(1000)
