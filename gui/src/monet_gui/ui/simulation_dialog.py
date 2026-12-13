"""Configuration submission, independent of the running job's lifetime."""
from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QFrame, QLabel, QPushButton,
                             QScrollArea, QVBoxLayout)

from monet_gui.ui.simulation_parameters import SimulationParameterForm
from monet_gui.ui.theme import resize_for_screen


class SimulationDialog(QDialog):
    def __init__(self, manager, parent=None):
        super().__init__(parent)
        self.setWindowTitle('New Simulation')
        self.manager = manager
        self.parameter_form = SimulationParameterForm(manager.contract,self)
        self.parameter_scroll = QScrollArea(self)
        self.parameter_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.parameter_scroll.setWidgetResizable(True)
        self.parameter_scroll.setWidget(self.parameter_form)
        self.run_button = QPushButton('Run Simulation',self)
        self.status_label = QLabel('Ready to run.',self)
        self.status_label.setWordWrap(True)
        self.result_label = QLabel('Simulations appear in the bottom list. Up to two simulations run at a time.',self)
        self.result_label.setWordWrap(True)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close,parent=self)
        self.buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.parameter_scroll, 1)
        for widget in (self.run_button, self.status_label, self.result_label, self.buttons):
            layout.addWidget(widget)
        resize_for_screen(self, 750, 440)
        self.run_button.clicked.connect(self._run_simulation)
        try:
            manager.prepare_storage()
        except (OSError,ValueError) as error:
            self.status_label.setText('Results storage unavailable.')
            self.result_label.setText(f'{error}\nRun Simulation will retry.')

    def _run_simulation(self):
        try:
            self.manager.submit(self.parameter_form.selections())
        except (OSError,ValueError,RuntimeError) as error:
            self.status_label.setText(str(error))
            return
        self.status_label.setText('Simulation submitted.')
        self.accept()
