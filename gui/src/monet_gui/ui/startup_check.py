from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
    QWidget,
    QLabel,
    QPushButton,
    QTextEdit,
    QSizePolicy,
    QVBoxLayout,
    QHBoxLayout,
)

from monet_gui.application.contract_detection import RemoteContractSource
from monet_gui.ui.contract_check_worker import ContractCheckWorker, CandidateRetrievalWorker
from monet_gui.ui.theme import resize_for_screen

# Official feed for the optional backend contract update check.
REMOTE_CONTRACT_SOURCE = RemoteContractSource(
    "https://raw.githubusercontent.com/MirkoZETA/monet-rcsa-exercise-tool/master/backend_contract.json"
)

from monet_gui.docker.docker_service import DockerService
from monet_gui.contract_storage import (
    load_active_contract, activate_contract, previous_contract_info,
    active_contract_path, previous_contract_path, rollback_contract,
    inspect_contract_recovery, recover_contract,
)
from monet_gui.backend_contract import ContractError, load_contract, local_contract_path


class StartupCheckWindow(QWidget):

    ready = pyqtSignal()
    update_available = pyqtSignal(object, object)  # ContractDetection, RemoteContractSource
    restart_requested = pyqtSignal()

    def __init__(self, contract=None, contract_path=None, *, remote_source=None):
        super().__init__()

        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
        )

        self.contract = contract
        self.contract_path = contract_path
        self._provided_contract = contract is not None
        self.docker_service = None
        self.remote_source = remote_source if remote_source is not None else REMOTE_CONTRACT_SOURCE
        self._remote_worker = None
        self._attempt = 0
        self._pending = False
        self._closed = False
        self._ready_sent = False
        self.pending_update = None
        self.last_detection = None
        self._phase = 'idle'
        self._candidate = None
        self._selected_revision = None
        self._selected_active_revision = None
        self.restart_required = False
        self._restart_issued = False
        self._recovery_plan = None
        self.recovery_backups = ()

        layout = QVBoxLayout(self)

        title = QLabel("MONet Exercise Tool")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        subtitle = QLabel("Preparing simulation environment")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.contract_label = QLabel("○ Backend contract: Pending")
        self.cli_label = QLabel("○ Docker CLI: Pending")
        self.engine_label = QLabel("○ Docker Engine: Pending")
        self.image_label = QLabel("○ MONet Simulator Image: Pending")
        self.status_label = QLabel("Starting checks...")
        for label in (self.contract_label, self.cli_label, self.engine_label,
                      self.image_label, self.status_label):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)

        self.details = QTextEdit()
        self.details.setReadOnly(True)
        self.details.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.details.setMinimumHeight(2 * self.details.fontMetrics().lineSpacing() + 8)
        self.details.setMaximumHeight(5 * self.details.fontMetrics().lineSpacing() + 8)
        self.details.hide()

        self.retry_button = QPushButton("Retry")
        self.error_button = QPushButton("View Error")
        self.close_button = QPushButton("Close")
        self.revert_button = QPushButton("Revert to Previous Backend")
        self.revert_button.hide()
        self.revert_button.clicked.connect(self._revert_previous)
        self.recover_button = QPushButton("Use Bundled Backend (Back Up Invalid Files)")
        self.recover_button.hide()
        self.recover_button.clicked.connect(self._recover_invalid)

        self.update_label = QLabel()
        self.update_label.setTextFormat(Qt.TextFormat.PlainText)
        self.update_label.setWordWrap(True)
        self.update_label.hide()
        self.continue_button = QPushButton("Continue with Current Contract")
        self.update_button = QPushButton("Update")
        self.update_button.setEnabled(False)
        self.continue_button.hide()
        self.update_button.hide()
        self.continue_button.clicked.connect(self._continue_current)
        self.update_button.clicked.connect(self._update_backend)

        # A second compact row keeps recovery actions inside the existing window.
        update_layout = QHBoxLayout()
        update_layout.addWidget(self.continue_button)
        update_layout.addWidget(self.update_button)
        recovery_layout = QHBoxLayout()
        recovery_layout.addWidget(self.revert_button)
        recovery_layout.addWidget(self.recover_button)
        button_layout = QHBoxLayout()
        button_layout.addWidget(self.retry_button)
        button_layout.addWidget(self.error_button)
        button_layout.addWidget(self.close_button)

        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addWidget(self.contract_label)
        layout.addWidget(self.cli_label)
        layout.addWidget(self.engine_label)
        layout.addWidget(self.image_label)
        layout.addWidget(self.status_label)
        layout.addWidget(self.update_label)
        layout.addWidget(self.details, 1)
        layout.addStretch(0)
        layout.addLayout(update_layout)
        layout.addLayout(recovery_layout)
        layout.addLayout(button_layout)

        self._show_error_actions(False)

        self.retry_button.clicked.connect(self._run_checks)
        self.error_button.clicked.connect(self._toggle_details)
        self.close_button.clicked.connect(self.close)

        resize_for_screen(self, 480, 340)
        self._center_window()

        QTimer.singleShot(0, self._run_checks)

    def _center_window(self) -> None:
        screen = QApplication.primaryScreen()

        if screen is not None:
            geometry = self.frameGeometry()
            geometry.moveCenter(
                screen.availableGeometry().center()
            )
            self.move(geometry.topLeft())

    def _show_error_actions(self, visible: bool) -> None:
        self.retry_button.setVisible(visible)
        self.error_button.setVisible(visible)
        self.close_button.setVisible(visible)

    def _run_checks(self) -> None:
        if self._closed or self._pending or self._remote_worker is not None:
            return
        if self.docker_service is not None and self.docker_service.is_checking:
            return
        if self.restart_required:
            self._request_restart()  # Explicit Retry after a failed launch only.
            return
        self._attempt += 1
        self._phase = 'checks'
        self._pending = True
        self._ready_sent = False
        self.pending_update = None
        self.update_label.hide()
        self.continue_button.hide()
        self.update_button.hide()
        self.update_button.setEnabled(False)
        self.revert_button.hide()
        self.recover_button.hide()
        self._recovery_plan = None
        self.contract_label.setText("… Backend contract: Loading...")
        self.cli_label.setText("○ Docker CLI: Pending")
        self.engine_label.setText("○ Docker Engine: Pending")
        self.image_label.setText("○ MONet Simulator Image: Pending")
        self.status_label.setText("Checking environment...")

        self.details.hide()
        self.details.clear()
        self.error_button.setText("View Error")
        self._show_error_actions(False)

        try:
            if self._provided_contract:
                self.contract.topology_parameter()
            elif self.contract_path is not None:
                self.contract = load_contract(self.contract_path, require_topology=True)
            else:
                self.contract = load_active_contract()
        except ContractError as error:
            self.contract_label.setText("✗ Backend contract: Invalid or unavailable")
            self._on_check_finished(False, str(error))
            self._offer_contract_recovery()
            return
        self.contract_label.setText("✓ Backend contract: Loaded")
        if self._offer_contract_recovery():
            return
        self._check_remote()

    def _check_remote(self):
        self._attempt_source = self.remote_source
        if not self._attempt_source.url:
            self._start_docker()
            return
        self.status_label.setText("Checking backend contract updates...")
        self._phase = 'detecting'
        self.close_button.show()
        worker = ContractCheckWorker(self._attempt, self._attempt_source, self.contract)
        self._remote_worker = worker
        worker.completed.connect(self._remote_finished)
        worker.finished.connect(lambda: self._remote_settled(worker))
        worker.launch()

    def _remote_settled(self, worker):
        if self._remote_worker is worker:
            self._remote_worker = None

    def _remote_finished(self, attempt, result):
        if not self._accept(attempt, 'detecting'):
            return
        self.last_detection = result
        if (result.state == 'update_available' and result.schema_supported
                and result.candidate_release and result.candidate_image and result.candidate_revision
                and result.current_revision == self.contract.revision
                and result.candidate_revision != result.current_revision):
            self._phase = 'decision'
            self.pending_update = (result, self._attempt_source)
            self.status_label.setText("Backend contract update available.")
            self._set_update_notice(result)
            self.update_label.show()
            self.continue_button.show()
            self.update_button.show()
            self.update_button.setEnabled(True)
            self.update_available.emit(result, self._attempt_source)
            return
        if result.message:
            self.details.setPlainText(f"Contract update check ({result.state}): {result.message}")
        self._start_docker()

    def _set_update_notice(self, result):
        release_changed = result.current_release != result.candidate_release
        image_changed = result.current_image != result.candidate_image
        metrics = self.update_label.fontMetrics()

        def compact_release(release):
            return metrics.elidedText(" ".join(release.split()), Qt.TextElideMode.ElideRight, 120)

        current = compact_release(result.current_release)
        if release_changed:
            candidate = compact_release(result.candidate_release)
            version = f"Backend version: {current} → {candidate}"
            image = "Docker image reference changes." if image_changed else "Docker image is unchanged."
            summary = f"{version}\n{image}"
        elif image_changed:
            summary = f"Docker image reference changes.\nBackend version {current} is unchanged."
        else:
            summary = f"Contract revision changes.\nBackend version {current} and Docker image are unchanged."

        self.update_label.setText(summary)
        self.details.setPlainText(
            f"Current backend version: {result.current_release}\n"
            f"Current Docker image: {result.current_image}\n"
            f"Current contract revision: {result.current_revision}\n\n"
            f"Available backend version: {result.candidate_release}\n"
            f"Available Docker image: {result.candidate_image}\n"
            f"Available contract revision: {result.candidate_revision}"
        )
        self.error_button.setText("View Details")
        self.error_button.show()

    def _continue_current(self):
        if self._closed or self._phase not in ('decision', 'update_failed', 'recovery_decision') or self.restart_required:
            return
        recovering = self._phase == 'recovery_decision'
        if recovering and self._recovery_plan.replace_active:
            return
        self._attempt += 1
        self._pending = True
        self.pending_update = None
        self.update_label.hide()
        self.continue_button.hide()
        self.update_button.hide()
        self.update_button.setEnabled(False)
        self.details.hide()
        self.error_button.setText('View Error')
        self.recover_button.hide()
        if recovering:
            self._check_remote()
        else:
            self._start_docker()

    def _offer_contract_recovery(self):
        # Explicit contract-path/test callers must never repair real user storage.
        if self._provided_contract or self.contract_path is not None:
            return False
        try:
            plan = inspect_contract_recovery()
            if plan is None:
                return False
            candidate = (load_contract(local_contract_path(), require_topology=True)
                         if plan.replace_active else self.contract)
            if candidate is None:
                return False
        except ContractError as error:
            self.details.setPlainText(self.details.toPlainText() + f'\nRecovery unavailable: {error}')
            return False
        self._recovery_plan = plan
        self._candidate = candidate
        self._selected_revision = candidate.revision
        self._phase = 'recovery_decision'
        self._pending = False
        self.revert_button.hide()
        self._show_error_actions(True)
        self.continue_button.setVisible(not plan.replace_active)
        self.recover_button.setText('Use Bundled Backend (Back Up Invalid Files)' if plan.replace_active
                                    else 'Archive Invalid Previous Contract')
        self.recover_button.setToolTip(f'Preserve invalid originals in {active_contract_path().parent} before changing storage.')
        self.recover_button.show()
        self.status_label.setText('Stored backend contract is invalid. Choose recovery or close.' if plan.replace_active
                                  else 'Previous backend contract is invalid. Archive it to enable updates, or continue.')
        self.details.setPlainText(self.details.toPlainText() +
            '\nRecovery preserves invalid originals as *.invalid-<unique ID>.json in the contracts folder. '
            'The required Docker image is checked before any contract change. '
            'Saved simulations and settings are untouched. '
            'An invalid previous contract cannot be used for rollback and blocks updates until archived.')
        return True

    def _recover_invalid(self):
        if self._closed or self._pending or self._phase not in ('recovery_decision', 'recovery_failed'):
            return
        self._attempt += 1
        self._pending = True
        self._hide_decision_actions()
        self.status_label.setText('Preparing the backend image before contract recovery...')
        self._start_image_check(self._candidate, 'preparing_recovery')

    def _recovery_failed(self, message):
        self._pending = False
        self._phase = 'recovery_failed'
        self.status_label.setText('Contract recovery did not complete. View error details or retry startup.')
        self.details.setPlainText(message)
        self._show_error_actions(True)
        self.recover_button.show()

    def _start_docker(self):
        if self._closed:
            return
        self._show_error_actions(False)
        self.revert_button.hide()
        self.status_label.setText("Checking environment...")
        self._start_image_check(self.contract, 'startup')

    def _start_image_check(self, contract, phase):
        self._phase = phase
        if self.docker_service is not None:
            QApplication.instance().aboutToQuit.disconnect(self.docker_service.shutdown)
            self.docker_service.deleteLater()
        service = DockerService(contract, self)
        self.docker_service = service
        attempt = self._attempt
        service.stage_started.connect(lambda stage: self._on_stage_started(stage) if self._accept(attempt, phase) else None)
        service.stage_finished.connect(lambda *args: self._on_stage_finished(*args) if self._accept(attempt, phase) else None)
        service.check_finished.connect(lambda ok, message: self._docker_finished(attempt, ok, message))
        service.progress_received.connect(lambda message: self._on_pull_progress(message) if self._accept(attempt, phase) else None)
        QApplication.instance().aboutToQuit.connect(service.shutdown)
        self.contract_label.setText("✓ Backend contract: Loaded")
        if phase == 'preparing_rollback':
            service.check_docker(allow_pull=False)
        else:
            service.check_docker()

    def _accept(self, attempt, phase):
        return not self._closed and attempt == self._attempt and self._pending and self._phase == phase

    def _update_backend(self):
        if self._closed or self._phase not in ('decision', 'update_failed') or self.pending_update is None:
            return
        result, source = self.pending_update
        self._attempt += 1
        self._pending = True
        self._phase = 'retrieving'
        self._selected_revision = result.candidate_revision
        self._selected_active_revision = result.current_revision
        self._candidate = None
        self._hide_decision_actions()
        self.update_label.hide()
        self.details.hide()
        self.status_label.setText('Retrieving and validating the selected backend contract...')
        worker = CandidateRetrievalWorker(self._attempt, source, self.contract, self._selected_revision)
        self._remote_worker = worker
        worker.completed.connect(self._candidate_finished)
        worker.finished.connect(lambda: self._remote_settled(worker))
        worker.launch()

    def _hide_decision_actions(self):
        self._show_error_actions(False)
        self.close_button.show()
        self.revert_button.hide()
        self.recover_button.hide()
        self.continue_button.hide()
        self.update_button.setEnabled(False)
        self.update_button.hide()
        self.details.hide()
        self.error_button.setText('View Error')

    def _candidate_finished(self, attempt, result):
        if not self._accept(attempt, 'retrieving'):
            return
        candidate, error = result
        if candidate is None:
            self._update_failed(error)
            return
        self._candidate = candidate
        self.status_label.setText('Preparing the selected backend image...')
        self._start_image_check(candidate, 'preparing_update')

    def _update_failed(self, message):
        self._pending = False
        self._phase = 'update_failed'
        self.status_label.setText('Backend update failed. The current version is unchanged.')
        self.details.setPlainText(message)
        self._show_error_actions(False)
        self.close_button.show()
        self.error_button.show()
        self.continue_button.show()
        self.update_button.setEnabled(True)
        self.update_button.show()

    def _offer_previous(self):
        self.revert_button.hide()
        try:
            current = load_contract(active_contract_path(), require_topology=True)
            previous = previous_contract_info()
            if previous is not None and previous.revision != current.revision:
                self.revert_button.setToolTip(f'Backend {previous.release}\n{previous.image}')
                self.revert_button.show()
        except ContractError as error:
            self.details.setPlainText(self.details.toPlainText() + f'\nPrevious backend unavailable: {error}')

    def _revert_previous(self):
        if self._closed or self._pending or self._phase not in ('failed', 'restart_failed'):
            return
        try:
            current = load_contract(active_contract_path(), require_topology=True)
            info = previous_contract_info()
            if info is None or info.revision == current.revision:
                raise ContractError('No different previous backend is available.')
            previous = load_contract(previous_contract_path(), require_topology=True)
            if previous.revision != info.revision:
                raise ContractError('Previous contract changed; retry startup before reverting.')
        except ContractError as error:
            self.details.setPlainText(str(error))
            self.revert_button.hide()
            return
        self._attempt += 1
        self._pending = True
        self._selected_revision = info.revision
        self._selected_active_revision = current.revision
        self._hide_decision_actions()
        self.details.hide()
        self.status_label.setText('Checking the previous backend image locally...')
        self._start_image_check(previous, 'preparing_rollback')

    def _request_restart(self):
        if self._closed or self._restart_issued or not self.restart_required:
            return
        self._restart_issued = True
        self._pending = False
        self._phase = 'restart'
        self._hide_decision_actions()
        self.status_label.setText('Backend contract saved. Restarting MONet GUI...')
        self.restart_requested.emit()

    def restart_failed(self, message):
        if self._closed or self._phase != 'restart':
            return
        self._restart_issued = False
        self._phase = 'restart_failed'
        self.status_label.setText('Backend saved, but restart failed. Retry or close and reopen MONet GUI.')
        self.details.setPlainText(message)
        self._show_error_actions(True)
        self._offer_previous()

    def _on_stage_started(self, stage: str) -> None:
        if stage == "cli":
            self.cli_label.setText("… Docker CLI: Checking...")
        elif stage == "engine":
            self.engine_label.setText("… Docker Engine: Checking...")
        elif stage == "image":
            self.image_label.setText(
                "… MONet Simulator Image: Checking..."
            )
            self.status_label.setText("Verifying simulator image...")
        elif stage == "pull":
            self.image_label.setText("… MONet Simulator Image: Downloading...")
            self.status_label.setText("Downloading the required simulator image...")

    def _on_pull_progress(self, message: str) -> None:
        lines = message.replace("\r", "\n").strip().splitlines()
        if lines:
            self.status_label.setText(f"Downloading: {lines[-1][:110]}")

    def _on_stage_finished(
        self, stage: str, success: bool, message: str
    ) -> None:
        symbol = "✓" if success else "✗"

        if stage == "cli":
            self.cli_label.setText(
                f"{symbol} Docker CLI: {message}"
            )
        elif stage == "engine":
            self.engine_label.setText(
                f"{symbol} Docker Engine: {message}"
            )
        elif stage in ("image", "pull"):
            if not success:
                message = "Failed; view error details."
            self.image_label.setText(
                f"{symbol} MONet Simulator Image: {message}"
            )

    def _docker_finished(self, attempt, success, message):
        if self._accept(attempt, 'startup'):
            self._on_check_finished(success, message)
        elif self._accept(attempt, 'preparing_recovery'):
            self._phase = 'saving'
            if success and not self.docker_service.image_id:
                success, message = False, 'Docker did not confirm a prepared image identity.'
            if not success:
                self._recovery_failed(message)
                return
            try:
                self.recovery_backups = recover_contract(self._recovery_plan, expected_revision=self._selected_revision)
            except ContractError as error:
                self._recovery_failed(str(error))
                return
            self.restart_required = True
            self._request_restart()
        elif self._accept(attempt, 'preparing_update') or self._accept(attempt, 'preparing_rollback'):
            updating = self._phase == 'preparing_update'
            self._phase = 'saving'  # Reject duplicate completion before any filesystem write.
            if success and not self.docker_service.image_id:
                success, message = False, 'Docker did not confirm a prepared image identity.'
            if not success:
                if updating:
                    self._update_failed(message)
                else:
                    self._on_check_finished(False, message)
                return
            try:
                if updating:
                    activate_contract(self._candidate, expected_revision=self._selected_revision,
                                      expected_active_revision=self._selected_active_revision)
                else:
                    rollback_contract(expected_revision=self._selected_revision,
                                      expected_active_revision=self._selected_active_revision)
            except ContractError as error:
                if updating:
                    self._update_failed(str(error))
                else:
                    self._on_check_finished(False, str(error))
                return
            self.restart_required = True
            self.pending_update = None
            self._request_restart()

    def _on_check_finished(
        self, success: bool, message: str
    ) -> None:
        if self._closed or (success and self.restart_required):
            return
        self._pending = False
        if success:
            if self._ready_sent:
                return
            self._ready_sent = True
            self._phase = 'ready'
            self.status_label.setText("Docker checks passed.")
            self.ready.emit()
        else:
            self._phase = 'failed'
            self.status_label.setText("Environment check failed.")
            self.details.setPlainText(message)
            self._show_error_actions(True)
            self._offer_previous()

    def _toggle_details(self) -> None:
        visible = not self.details.isVisible()
        self.details.setVisible(visible)

        subject = "Details" if self._phase == 'decision' else "Error"
        self.error_button.setText(f"{'Hide' if visible else 'View'} {subject}")

    def closeEvent(self, event):
        self._closed = True
        self._attempt += 1
        self._pending = False
        self.pending_update = None
        self._phase = 'closed'
        if self.docker_service is not None:
            self.docker_service.cancel_check()
        # In-flight detection is application-owned, never forcibly terminated.
        super().closeEvent(event)
