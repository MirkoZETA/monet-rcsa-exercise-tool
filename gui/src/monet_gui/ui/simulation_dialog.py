"""Configuration submission, independent of the running job's lifetime."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QFrame, QLabel, QScrollArea, QVBoxLayout, QWidget

from monet_gui.ui.simulation_parameters import SimulationParameterForm
from monet_gui.ui.theme import fit_scroll_dialog, set_dialog_spacing, style_dialog_buttons, style_heading, style_text


class SimulationDialog(QDialog):
    def __init__(self, manager, parent=None):
        super().__init__(parent)
        self.setWindowTitle('New Simulation')
        self.manager = manager
        self.parameter_scroll = QScrollArea(self)
        self.parameter_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.parameter_scroll.setWidgetResizable(True)
        content = QWidget(self.parameter_scroll)
        body = QVBoxLayout(content)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.parameter_form = SimulationParameterForm(manager.contract, content)
        body.addWidget(self.parameter_form)
        body.addStretch()
        self.parameter_scroll.setWidget(content)
        self.status_label = QLabel('Ready to run.', self)
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setWordWrap(True)
        self.status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        style_text(self.status_label, 'error')
        self.status_label.hide()
        self.result_label = QLabel(self._queue_help(), self)
        self.result_label.setTextFormat(Qt.TextFormat.PlainText)
        self.result_label.setWordWrap(True)
        style_text(self.result_label, 'muted')
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, parent=self)
        self.run_button = self.buttons.addButton('Run Simulation', QDialogButtonBox.ButtonRole.AcceptRole)
        style_dialog_buttons(self.buttons, self.run_button)
        self.buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        set_dialog_spacing(layout)
        heading = QLabel('New Simulation', self)
        style_heading(heading, prominent=True)
        layout.addWidget(heading)
        layout.addWidget(self.parameter_scroll, 1)
        layout.addWidget(self.status_label)
        layout.addWidget(self.result_label)
        layout.addWidget(self.buttons)
        self.run_button.clicked.connect(self._run_simulation)
        try:
            manager.prepare_storage()
        except (OSError, ValueError) as error:
            self.status_label.setText('Results storage unavailable.')
            self.status_label.show()
            self.result_label.setText(f'{error}\nRun Simulation will retry.')
        fit_scroll_dialog(self, self.parameter_scroll, 660)

    def _queue_help(self):
        return (f'Simulations appear in Active Simulations. '
                f'Up to {self.manager.max_concurrency} can run at a time.')

    def _run_simulation(self):
        try:
            self.manager.submit(self.parameter_form.selections())
        except (OSError,ValueError,RuntimeError) as error:
            self.status_label.setText(str(error))
            self.status_label.show()
            return
        self.status_label.setText('Ready to run.')
        self.status_label.hide()
        self.result_label.setText(self._queue_help())
        self.accept()
