"""Configuration submission, independent of the running job's lifetime."""
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPushButton, QVBoxLayout

from monet_gui.ui.simulation_parameters import SimulationParameterForm


class SimulationDialog(QDialog):
    def __init__(self, manager, parent=None):
        super().__init__(parent)
        self.setWindowTitle('New Simulation')
        self.resize(750, 440)
        self.manager = manager
        self._last_job_id = None
        self.parameter_form = SimulationParameterForm(manager.contract,self)
        self.run_button = QPushButton('Run Simulation',self)
        self.status_label = QLabel('Ready to run.',self)
        self.result_label = QLabel('Simulations appear in the bottom list. Up to two simulations run at a time.',self)
        self.result_label.setWordWrap(True)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close,parent=self)
        self.buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        for widget in (self.parameter_form,self.run_button,self.status_label,self.result_label,self.buttons):layout.addWidget(widget)
        self.run_button.clicked.connect(self._run_simulation)
        try:
            manager.prepare_storage()
        except (OSError,ValueError) as error:
            self.status_label.setText('Results storage unavailable.')
            self.result_label.setText(f'{error}\nRun Simulation will retry.')

    @property
    def is_running(self):
        return self.manager.is_busy

    def _run_simulation(self):
        try:
            job=self.manager.submit(self.parameter_form.selections())
        except (OSError,ValueError,RuntimeError) as error:
            self.status_label.setText(str(error))
            return
        self._last_job_id=job.job_id
        self.status_label.setText('Simulation submitted.')
        self.accept()
