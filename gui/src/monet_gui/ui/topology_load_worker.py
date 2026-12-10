"""One finite resource load, using application-owned startup-worker lifetime."""
from PyQt6.QtCore import QObject, QThread, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import QApplication

_running = set()


class TopologyLoadWorker(QThread):
    completed = pyqtSignal(str, str)

    def __init__(self, resolver, topology_id):
        super().__init__(QApplication.instance())
        self.resolver = resolver
        self.topology_id = topology_id
        self.error = ''

    @classmethod
    def shared(cls, resolver, topology_id):
        for worker in tuple(_running):
            if worker.resolver is resolver and worker.topology_id == topology_id and not worker.isFinished():
                return worker
        return cls(resolver, topology_id)

    def run(self):
        error = ''
        try:
            self.resolver.load(self.topology_id, allow_extract=True)
        except Exception as failure:
            error = str(failure)
        self.error = error
        self.completed.emit(self.topology_id, error)

    def launch(self):
        if self in _running:
            return
        _running.add(self)
        QApplication.instance().aboutToQuit.connect(self.wait)
        self.finished.connect(self._release)
        self.start()

    def _release(self):
        QApplication.instance().aboutToQuit.disconnect(self.wait)
        _running.discard(self)
        self.deleteLater()


class GalleryTopologyPreparation(QObject):
    """Gallery request status only; graphs and extraction stay in the existing resolver."""
    changed = pyqtSignal(str)

    def __init__(self, resolver, parent=None):
        super().__init__(parent)
        self.resolver = resolver
        self._workers = {}
        self._errors = {}
        self._closed = False

    def request(self, topology_id):
        if self._closed:
            return 'Topology preparation is closed.'
        if topology_id in self._errors:
            return f'Topology {topology_id} could not be prepared: {self._errors[topology_id]} Use View → Retry Plot Resources.'
        if topology_id not in self._workers:
            worker = TopologyLoadWorker.shared(self.resolver, topology_id)
            self._workers[topology_id] = worker
            worker.finished.connect(self._settled)
            worker.launch()
        return f'Loading topology {topology_id}…'

    def error(self, topology_id):
        return self._errors.get(topology_id)

    @pyqtSlot()
    def _settled(self):
        worker = self.sender()
        topology_id = next((key for key, value in self._workers.items() if value is worker), None)
        if topology_id is None:
            return
        self._workers.pop(topology_id)
        if self._closed:
            return
        if worker.error:
            self._errors[topology_id] = worker.error
        else:
            self._errors.pop(topology_id, None)
        self.changed.emit(topology_id)

    def retry(self):
        if self._closed:
            return
        failed = tuple(self._errors)
        self._errors.clear()
        for topology_id in failed:
            self.changed.emit(topology_id)

    def close(self):
        # Workers remain application-owned and finite; closing never kills extraction.
        self._closed = True
