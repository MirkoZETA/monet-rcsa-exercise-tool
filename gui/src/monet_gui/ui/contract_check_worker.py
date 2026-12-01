"""One startup check in a QThread; application ownership outlives a closed window."""
from copy import deepcopy
from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtWidgets import QApplication
from monet_gui.application.contract_detection import detect_contract_change, ContractDetection, retrieve_candidate

_running = set()


class ContractCheckWorker(QThread):
    completed = pyqtSignal(int, object)

    def __init__(self, attempt, source, contract):
        super().__init__(QApplication.instance())
        self.attempt = attempt
        self.source = source
        self.contract = deepcopy(contract)

    def run(self):
        try:
            result = detect_contract_change(self.source, current=self.contract)
        except Exception as error:
            result = ContractDetection('retrieval_error', self.contract.data['backend']['release'],
                                       self.contract.docker_image, self.contract.revision, message=str(error))
        self.completed.emit(self.attempt, result)

    def launch(self):
        _running.add(self)
        app = QApplication.instance()
        app.aboutToQuit.connect(self.wait)
        self.finished.connect(self._release)
        self.start()

    def _release(self):
        QApplication.instance().aboutToQuit.disconnect(self.wait)
        _running.discard(self)
        self.deleteLater()


class CandidateRetrievalWorker(ContractCheckWorker):
    """Same application-owned lifetime; delivers (candidate, error) without writes."""
    def __init__(self, attempt, source, contract, expected_revision):
        super().__init__(attempt, source, contract)
        self.expected_revision = expected_revision

    def run(self):
        try:
            candidate = retrieve_candidate(self.source, expected_revision=self.expected_revision)
            result = (candidate, '')
        except Exception as error:
            result = (None, str(error))
        self.completed.emit(self.attempt, result)
