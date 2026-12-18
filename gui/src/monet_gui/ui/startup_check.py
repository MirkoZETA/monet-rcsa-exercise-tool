from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QFontDatabase, QTextOption
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QPlainTextEdit,
    QScrollArea,
    QWidget,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QHBoxLayout,
)

from monet_gui import APPLICATION_DISPLAY_NAME, application_version
from monet_gui.application.contract_detection import RemoteContractSource
from monet_gui.ui.contract_check_worker import ContractCheckWorker, CandidateRetrievalWorker
from monet_gui.ui.theme import (BORDER, NAVY, RADIUS, SURFACE, BrandMark, application_icon,
                               available_client_size, resize_for_screen, style_button, style_heading, style_text)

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
    _CHECK_HEIGHT = 298
    _DECISION_HEIGHT = 384
    _DETAILS_HEIGHT = 504

    ready = pyqtSignal()
    update_available = pyqtSignal(object, object)  # ContractDetection, RemoteContractSource
    restart_requested = pyqtSignal()

    def __init__(self, contract=None, contract_path=None, *, remote_source=None):
        super().__init__()

        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle(f'{APPLICATION_DISPLAY_NAME} Startup')
        self.setWindowIcon(application_icon())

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
        self._compact_height = self._CHECK_HEIGHT

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QFrame(self)
        header.setObjectName('startupHeader')
        header.setStyleSheet(f'QFrame#startupHeader {{ background: {NAVY}; }}'
                             f'QFrame#startupHeader QLabel {{ color: {SURFACE}; }}')
        brand = QHBoxLayout(header)
        brand.setContentsMargins(20, 11, 20, 11)
        brand.setSpacing(12)
        brand.addWidget(BrandMark(44, header))
        identity = QVBoxLayout()
        identity.setSpacing(2)
        title = QLabel(APPLICATION_DISPLAY_NAME, header)
        style_heading(title, prominent=True)
        identity.addWidget(title)
        version = QApplication.instance().applicationVersion() or application_version()
        identity.addWidget(QLabel(f'Version {version}' if version else 'Version unavailable', header))
        brand.addLayout(identity, 1)
        layout.addWidget(header)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(20, 14, 20, 10)
        content_layout.setSpacing(8)
        heading = QLabel('Simulation environment', content)
        style_heading(heading)
        content_layout.addWidget(heading)
        checks = QFrame(content)
        checks.setObjectName('startupChecks')
        checks.setStyleSheet(f'QFrame#startupChecks {{ background: {SURFACE};'
                             f' border: 1px solid {BORDER}; border-radius: {RADIUS}px; }}')
        check_layout = QGridLayout(checks)
        check_layout.setContentsMargins(12, 9, 12, 9)
        check_layout.setHorizontalSpacing(20)
        check_layout.setVerticalSpacing(6)
        self.contract_label = QLabel(checks)
        self.cli_label = QLabel(checks)
        self.engine_label = QLabel(checks)
        self.image_label = QLabel(checks)
        self._checks = {
            'contract': ('Backend contract', self.contract_label),
            'cli': ('Docker CLI', self.cli_label),
            'engine': ('Docker engine', self.engine_label),
            'image': ('Simulator image', self.image_label),
        }
        for row, (stage, (name, state)) in enumerate(self._checks.items()):
            check_layout.addWidget(QLabel(name, checks), row, 0)
            check_layout.addWidget(state, row, 1)
            state.setTextFormat(Qt.TextFormat.PlainText)
            self._set_check(stage, 'pending', 'Pending')
        check_layout.setColumnStretch(0, 1)
        content_layout.addWidget(checks)

        self.status_label = QLabel(content)
        style_heading(self.status_label)
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setWordWrap(True)
        content_layout.addWidget(self.status_label)
        self.update_label = QLabel(content)
        self.update_label.setTextFormat(Qt.TextFormat.PlainText)
        self.update_label.setWordWrap(True)
        self.update_label.hide()
        content_layout.addWidget(self.update_label)

        self.details = QPlainTextEdit(content)
        self.details.setAccessibleName('Startup technical details')
        self.details.setReadOnly(True)
        self.details.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.details.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.details.setFixedHeight(6 * self.details.fontMetrics().lineSpacing() + 12)
        self.details.hide()
        content_layout.addWidget(self.details)
        content_layout.addStretch()
        self.check_scroll = QScrollArea(self)
        self.check_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.check_scroll.setWidgetResizable(True)
        self.check_scroll.setWidget(content)
        layout.addWidget(self.check_scroll, 1)

        self.retry_button = QPushButton('Retry')
        style_button(self.retry_button, 'primary', compact=True)
        self.error_button = QPushButton('View Error')
        self.close_button = QPushButton('Close')
        self.revert_button = QPushButton('Revert to Previous Backend')
        self.revert_button.hide()
        self.revert_button.clicked.connect(self._revert_previous)
        self.recover_button = QPushButton('Use Bundled Backend (Back Up Invalid Files)')
        self.recover_button.hide()
        self.recover_button.clicked.connect(self._recover_invalid)

        self.continue_button = QPushButton('Continue with Current Contract')
        self.update_button = QPushButton('Update')
        self.update_button.setEnabled(False)
        self.continue_button.hide()
        self.update_button.hide()
        self.continue_button.clicked.connect(self._continue_current)
        self.update_button.clicked.connect(self._update_backend)
        style_button(self.continue_button, 'primary', compact=True)
        for button in (self.error_button, self.close_button, self.revert_button, self.recover_button,
                       self.update_button):
            style_button(button, compact=True)

        actions = QVBoxLayout()
        actions.setContentsMargins(20, 2, 20, 14)
        actions.setSpacing(6)
        update_layout = QHBoxLayout()
        update_layout.addStretch()
        update_layout.addWidget(self.update_button)
        update_layout.addWidget(self.continue_button)
        recovery_layout = QHBoxLayout()
        recovery_layout.addStretch()
        recovery_layout.addWidget(self.revert_button)
        recovery_layout.addWidget(self.recover_button)
        button_layout = QHBoxLayout()
        button_layout.addWidget(self.error_button)
        button_layout.addStretch()
        button_layout.addWidget(self.close_button)
        button_layout.addWidget(self.retry_button)
        actions.addLayout(update_layout)
        actions.addLayout(recovery_layout)
        actions.addLayout(button_layout)
        layout.addLayout(actions)
        self.setTabOrder(self.update_button, self.continue_button)
        self.setTabOrder(self.continue_button, self.revert_button)
        self.setTabOrder(self.revert_button, self.recover_button)
        self.setTabOrder(self.recover_button, self.error_button)
        self.setTabOrder(self.error_button, self.close_button)
        self.setTabOrder(self.close_button, self.retry_button)

        self._show_error_actions(False)

        self.retry_button.clicked.connect(self._run_checks)
        self.error_button.clicked.connect(self._toggle_details)
        self.close_button.clicked.connect(self.close)

        self._set_status('Starting checks…')
        self._fit_height(self._compact_height, width=550)
        self._center_window()

        QTimer.singleShot(0, self._run_checks)

    def _set_check(self, stage, state, text, detail=''):
        name, label = self._checks[stage]
        symbol, tone = {'pending': ('○', 'muted'), 'checking': ('…', 'info'),
                        'ready': ('✓', 'success'), 'failed': ('×', 'error')}[state]
        label.setText(f'{symbol}  {text}')
        label.setAccessibleName(f'{name}: {text}')
        label.setToolTip(detail)
        style_text(label, tone)

    def _set_status(self, message, tone='info', *, decision=False):
        self.status_label.setText(message)
        style_text(self.status_label, tone)
        height = self._DECISION_HEIGHT if decision else self._CHECK_HEIGHT
        if height != self._compact_height:
            self._compact_height = height
            if self.details.isHidden():
                self._fit_height(height)

    def _fit_height(self, height, *, width=None):
        # A Wayland configure can arrive after a startup state changes. Keep
        # the requested footprint as a minimum, bounded by the current screen.
        self.setMinimumHeight(min(height, available_client_size(self).height()))
        resize_for_screen(self, self.width() if width is None else width, height)

    def _center_window(self) -> None:
        screen = QApplication.primaryScreen()

        if screen is not None:
            geometry = self.frameGeometry()
            geometry.moveCenter(
                screen.availableGeometry().center()
            )
            self.move(geometry.topLeft())

    def _show_error_actions(self, visible: bool) -> None:
        if visible:
            style_button(self.retry_button, 'secondary' if self._phase == 'recovery_decision' else 'primary',
                         compact=True)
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
        for stage in self._checks:
            self._set_check(stage, 'pending', 'Pending')
        self._set_check('contract', 'checking', 'Loading…')
        self._set_status('Checking the simulation environment…')
        self.retry_button.setText('Retry')

        self._close_details()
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
            self._set_check('contract', 'failed', 'Unavailable')
            self._on_check_finished(False, str(error))
            self._offer_contract_recovery()
            return
        self._set_check('contract', 'ready', 'Loaded')
        if self._offer_contract_recovery():
            return
        self._check_remote()

    def _check_remote(self):
        self._attempt_source = self.remote_source
        if not self._attempt_source.url:
            self._start_docker()
            return
        self._set_status('Checking for backend contract updates…')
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
            self._set_update_notice(result)
            self.update_label.show()
            self.continue_button.show()
            self.update_button.show()
            self.update_button.setEnabled(True)
            self._set_status('Optional backend contract update available.', decision=True)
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
        self._close_details()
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
        style_button(self.recover_button, 'primary' if plan.replace_active else 'secondary', compact=True)
        self.recover_button.show()
        self._set_status('Stored backend contract is invalid. Choose recovery or close.' if plan.replace_active
                         else 'Previous backend contract is invalid. Archive it to enable updates, or continue.',
                         'warning', decision=True)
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
        self._set_status('Preparing the backend image before contract recovery…')
        self._start_image_check(self._candidate, 'preparing_recovery')

    def _recovery_failed(self, message):
        self._pending = False
        self._phase = 'recovery_failed'
        self._set_status('Contract recovery did not complete. View error details or retry startup.', 'error', decision=True)
        self.details.setPlainText(message)
        self._show_error_actions(True)
        style_button(self.recover_button, compact=True)
        self.recover_button.show()

    def _start_docker(self):
        if self._closed:
            return
        self._show_error_actions(False)
        self.revert_button.hide()
        self._set_status('Checking the simulation environment…')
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
        self._set_check('contract', 'ready', 'Loaded')
        for stage in ('cli', 'engine', 'image'):
            self._set_check(stage, 'pending', 'Pending')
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
        self._set_status('Retrieving and validating the selected backend contract…')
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
        self._close_details()
        self.error_button.setText('View Error')

    def _candidate_finished(self, attempt, result):
        if not self._accept(attempt, 'retrieving'):
            return
        candidate, error = result
        if candidate is None:
            self._update_failed(error)
            return
        self._candidate = candidate
        self._set_status('Preparing the selected backend image…')
        self._start_image_check(candidate, 'preparing_update')

    def _update_failed(self, message):
        self._pending = False
        self._phase = 'update_failed'
        self._set_status('Backend update failed. The current version is unchanged.', 'error', decision=True)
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
        self._set_status('Checking the previous backend image locally…')
        self._start_image_check(previous, 'preparing_rollback')

    def _request_restart(self):
        if self._closed or self._restart_issued or not self.restart_required:
            return
        self._restart_issued = True
        self._pending = False
        self._phase = 'restart'
        self._hide_decision_actions()
        self._set_status(f'Backend contract saved. Restarting {APPLICATION_DISPLAY_NAME}…', 'success')
        self.restart_requested.emit()

    def restart_failed(self, message):
        if self._closed or self._phase != 'restart':
            return
        self._restart_issued = False
        self._phase = 'restart_failed'
        self._set_status(f'Restart required. Retry the restart or close and reopen {APPLICATION_DISPLAY_NAME}.', 'warning', decision=True)
        self.retry_button.setText('Retry Restart')
        self.details.setPlainText(message)
        self._show_error_actions(True)
        self._offer_previous()

    def _on_stage_started(self, stage: str) -> None:
        if stage in ('cli', 'engine', 'image'):
            self._set_check(stage, 'checking', 'Checking…')
        if stage == 'image':
            self._set_status('Verifying the simulator image…')
        elif stage == 'pull':
            self._set_check('image', 'checking', 'Downloading…')
            self._set_status('Downloading the required simulator image…')

    def _on_pull_progress(self, message: str) -> None:
        lines = message.replace("\r", "\n").strip().splitlines()
        if lines:
            self._set_status(f'Downloading: {lines[-1][:110]}')

    def _on_stage_finished(
        self, stage: str, success: bool, message: str
    ) -> None:
        if stage == 'pull' and success:
            self._set_check('image', 'checking', 'Verifying…', message)
        elif stage in ('cli', 'engine', 'image', 'pull'):
            check = 'image' if stage == 'pull' else stage
            ready_text = 'Ready' if check == 'image' else 'Available'
            self._set_check(check, 'ready' if success else 'failed', ready_text if success else 'Failed',
                            message if success else '')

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
            self._set_status('Simulation environment ready.', 'success')
            self.ready.emit()
        else:
            self._phase = 'failed'
            self._set_status('Environment check failed. View the error or retry.', 'error', decision=True)
            self.details.setPlainText(message)
            self._show_error_actions(True)
            self._offer_previous()

    def _toggle_details(self) -> None:
        visible = not self.details.isVisible()
        subject = "Details" if self._phase == 'decision' else "Error"
        self.error_button.setText(f"{'Hide' if visible else 'View'} {subject}")
        if visible:
            self.details.show()
            self._fit_height(self._DETAILS_HEIGHT)
            self.details.setFocus()
            QTimer.singleShot(0, self._reveal_details)
        else:
            self._close_details()

    def _close_details(self):
        if not self.details.isHidden():
            self.details.hide()
            self._fit_height(self._compact_height)

    def _reveal_details(self):
        if self.details.isVisible():
            self.check_scroll.ensureVisible(0, self.details.geometry().bottom(), 0, 4)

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
