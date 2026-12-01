"""GUI-thread job ownership around the existing asynchronous simulator runner."""
from collections import deque
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from types import MappingProxyType
from typing import Mapping
from uuid import uuid4

from PyQt6.QtCore import QObject, QCoreApplication, QProcess, QThread, QTimer, pyqtSignal

from monet_gui.contract_storage import load_active_contract
from monet_gui.application.run_workspace import ensure_results_directory
from monet_gui.application.saved_runs import SavedRun, read_saved_run
from monet_gui.application.simulation_config import build_simulator_arguments
from monet_gui.application.simulator_runner import SimulatorRunner
from monet_gui.backend_contract import load_contract, local_contract_path

LOG_TAIL_LIMIT = 65536


def _now():
    return datetime.now().astimezone().isoformat()


@dataclass(frozen=True)
class SimulationJob:
    job_id: str
    configuration: Mapping[str, object]
    status: str = 'Queued'
    phase: str = 'Queued'
    created_at: str = ''
    started_at: str | None = None
    finished_at: str | None = None
    workspace_root: Path | None = None
    stdout_path: Path | None = None
    stderr_path: Path | None = None
    saved_result: SavedRun | None = None
    message: str = ''
    error: str | None = None
    log_tail: str = ''


class JobManager(QObject):
    job_added = pyqtSignal(str)
    job_changed = pyqtSignal(str, object)
    job_log = pyqtSignal(str, str, str)
    job_finished = pyqtSignal(str, object)
    busy_changed = pyqtSignal(bool)

    def __init__(self, parent=None, *, contract=None, results_dir=None, runner_factory=None, max_concurrency=2):
        super().__init__(parent)
        app = QCoreApplication.instance()
        if app is not None and self.thread() != app.thread():
            raise RuntimeError('JobManager must belong to the GUI thread.')
        if type(max_concurrency) is not int or max_concurrency < 1:
            raise ValueError('Maximum concurrency must be a positive integer.')
        self._max_concurrency = max_concurrency
        self._dispatching = False
        self.contract = contract if contract is not None else load_active_contract()
        self.results_dir = results_dir
        self._runner_factory = runner_factory or SimulatorRunner
        self._jobs = {}
        self._runners = {}
        self._active = set()
        self._finalizing = set()
        self._queue = deque()
        self._contracts = {}

    def _check_thread(self):
        if QThread.currentThread() != self.thread():
            raise RuntimeError('Job operations must run on the GUI thread.')

    @property
    def jobs(self):
        return tuple(self._jobs.values())

    def job(self, job_id):
        return self._jobs[job_id]

    @property
    def max_concurrency(self):
        return self._max_concurrency

    @property
    def is_busy(self):
        return bool(self._active or self._queue)

    def prepare_storage(self):
        self._check_thread()
        self.results_dir = ensure_results_directory(self.results_dir)
        return self.results_dir

    def submit(self, selections=None):
        self._check_thread()
        contract = deepcopy(self.contract)
        build_simulator_arguments(contract, selections, runtime_paths={'output_folder':'/results/reports'})
        configuration = MappingProxyType({**contract.defaults, **deepcopy(selections or {})})
        job = SimulationJob(str(uuid4()), configuration, created_at=_now())
        was_busy = self.is_busy
        self._jobs[job.job_id] = job
        self._contracts[job.job_id] = contract
        self._queue.append(job.job_id)
        if not was_busy:
            self.busy_changed.emit(True)
        self.job_added.emit(job.job_id)
        QTimer.singleShot(0, self._dispatch)
        return job

    def _dispatch(self):
        if self._dispatching:
            return
        self._dispatching = True
        try:
            while self._queue and len(self._active) < self.max_concurrency:
                job_id = self._queue.popleft()
                self._active.add(job_id)  # Reserve before any reentrant Qt observer.
                self._start(job_id)
        finally:
            self._dispatching = False

    def _change(self, job_id, **changes):
        job = replace(self._jobs[job_id], **changes)
        self._jobs[job_id] = job
        self.job_changed.emit(job_id, job)
        return job

    def _live(self, job_id):
        return job_id in self._active and self._jobs[job_id].status == 'Running'

    def _paths(self, job_id):
        runner = self._runners.get(job_id)
        if runner is None:
            return {}
        root = runner.workspace.root if runner.workspace is not None else runner.workspace_root
        if root is None:
            return {}
        self.results_dir = runner.results_dir
        return dict(workspace_root=root, stdout_path=root/'logs/stdout.raw', stderr_path=root/'logs/stderr.raw')

    def _start(self, job_id):
        if job_id not in self._active or self._jobs[job_id].status != 'Queued':
            return
        self._change(job_id, status='Running', phase='Preparation', started_at=_now())
        try:
            runner = self._runner_factory(self, results_dir=self.results_dir,
                                          contract=self._contracts.pop(job_id))
            self._runners[job_id] = runner
            runner.phase_changed.connect(lambda phase, key=job_id: self._phase(key, phase))
            runner.status_changed.connect(lambda message, key=job_id: self._status(key, message))
            runner.log_received.connect(lambda stream, text, key=job_id: self._log(key, stream, text))
            runner.run_finished.connect(lambda ok, message, key=job_id: self._finish(key, ok, message))
            runner.start_smoke_test(dict(self._jobs[job_id].configuration))
        except Exception as error:
            # A failed execution context must not strand its slot or neighbours.
            self._finish(job_id, False, str(error))

    def _phase(self, job_id, phase):
        if self._live(job_id):
            self._change(job_id, phase=phase, **self._paths(job_id))

    def _status(self, job_id, message):
        if self._live(job_id):
            self._change(job_id, message=message, **self._paths(job_id))

    def _log(self, job_id, stream, text):
        if not self._live(job_id):
            return
        chunk = text[-LOG_TAIL_LIMIT:]
        tail = (self._jobs[job_id].log_tail+'['+stream+'] '+chunk)[-LOG_TAIL_LIMIT:]
        self._change(job_id, log_tail=tail)
        self.job_log.emit(job_id, stream, chunk)

    def _finish(self, job_id, success, message):
        if not self._live(job_id) or job_id in self._finalizing:
            return
        self._finalizing.add(job_id)
        self._change(job_id, phase='Finalization', **self._paths(job_id))
        root = self._jobs[job_id].workspace_root
        saved = read_saved_run(root) if success and root is not None else None
        if success and saved is None:
            success = False
            message += ' | Saved result is not eligible for visualization.'
        job = self._change(job_id, status='Completed' if success else 'Failed',
                           phase='Finished', finished_at=_now(), saved_result=saved,
                           message=message, error=None if success else message)
        self.job_finished.emit(job_id, job)
        # Keep capacity through every terminal observer and the runner's return.
        QTimer.singleShot(0, lambda key=job_id: self._release(key))

    def _release(self, job_id):
        if job_id not in self._active:
            return
        runner = self._runners.get(job_id)
        if runner is not None and (runner._process.state() != QProcess.ProcessState.NotRunning
                                   or runner.docker_service.is_checking):
            QTimer.singleShot(20, lambda key=job_id: self._release(key))
            return
        self._active.remove(job_id)
        self._finalizing.discard(job_id)
        if self._queue:
            QTimer.singleShot(0, self._dispatch)
        if not self.is_busy:
            self.busy_changed.emit(False)
