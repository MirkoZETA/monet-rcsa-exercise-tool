"""GUI-thread job ownership around the existing asynchronous simulator runner."""
from collections import deque
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
import re
from time import monotonic
from types import MappingProxyType
from typing import Mapping
from uuid import uuid4

from PyQt6.QtCore import QObject, QCoreApplication, QThread, QTimer, pyqtSignal

from monet_gui.contract_storage import load_active_contract
from monet_gui.application.run_workspace import ensure_results_directory
from monet_gui.application.saved_runs import SavedRun, read_saved_run
from monet_gui.application.simulation_config import build_simulator_arguments
from monet_gui.application.simulator_runner import SimulatorRunner

LOG_TAIL_LIMIT = 65536
# CSI covers SGR, cursor and erase commands. OSC 8 delimits hyperlinks.
_CSI = r"(?:\x1b\[|\x9b)[0-?]{0,128}[ -/]{0,16}"
_OSC_LINK = r"(?:\x1b\]|\x9d)8;[^\x07\x1b\x9c\r\n]{0,2048}"
_TERMINAL_FORMAT = re.compile(
    rf"{_CSI}[@-~]|{_OSC_LINK}(?:\x07|\x1b\\|\x9c)"
    rf"|(?P<partial>(?:{_CSI}|{_OSC_LINK}\x1b?|(?:\x1b\]|\x9d)8?|\x1b)\Z)"
    rf"|(?:{_CSI}|{_OSC_LINK})(?=[\r\n\x1b\x9b\x9d])"
)


def strip_terminal_formatting(text: str) -> tuple[str, str]:
    """Return display text and any incomplete sequence to carry to the next chunk."""
    pending = ""

    def remove(match):
        nonlocal pending
        pending = match["partial"] or ""
        return ""

    return _TERMINAL_FORMAT.sub(remove, text), pending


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
    invalid_report: str | None = None
    display_log_tail: str = ''
    execution_started: float | None = None
    execution_finished: float | None = None

    def elapsed_seconds(self, now: float) -> int | None:
        if self.execution_started is None:
            return None
        end = self.execution_finished if self.execution_finished is not None else now
        return int(max(0, end - self.execution_started))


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
        self._reported_busy = False
        self.contract = contract if contract is not None else load_active_contract()
        self.results_dir = results_dir
        self._runner_factory = runner_factory or SimulatorRunner
        self._jobs = {}
        self._runners = {}
        self._active = set()
        self._finalizing = set()
        self._queue = deque()
        self._contracts = {}
        self._log_fragments = {}
        self._last_log_stream = {}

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

    def _notify_busy(self):
        busy = self.is_busy
        if busy != self._reported_busy:
            self._reported_busy = busy
            self.busy_changed.emit(busy)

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
        self._jobs[job.job_id] = job
        self._contracts[job.job_id] = contract
        self._queue.append(job.job_id)
        self._notify_busy()
        self.job_added.emit(job.job_id)
        QTimer.singleShot(0, self._dispatch)
        return job

    def can_cancel(self, job_id):
        job = self._jobs.get(job_id)
        if job is None or job_id in self._finalizing:
            return False
        if job.status == 'Queued':
            return job_id in self._queue
        runner = self._runners.get(job_id)
        return job.status == 'Running' and (runner is None or runner.can_cancel)

    def cancel(self, job_id):
        self._check_thread()
        if not self.can_cancel(job_id):
            return False

        if self._jobs[job_id].status == 'Queued':
            self._queue.remove(job_id)
            self._contracts.pop(job_id)
            job = self._change(job_id, status='Cancelled', phase='Finished', finished_at=_now(),
                               configuration=MappingProxyType({}), message='Cancelled while queued.')
            self.job_finished.emit(job_id, job)
            self._notify_busy()
            return True

        runner = self._runners.get(job_id)
        if runner is not None and not runner.request_cancel():
            return False
        self._change(job_id, status='Cancelling', phase='Cancelling', message='Cancellation requested.')
        return True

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
        return job_id in self._active and self._jobs[job_id].status in {'Running', 'Cancelling'}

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
        self._change(job_id, status='Running', phase='Preparation', started_at=_now(),
                     execution_started=monotonic())
        if self._jobs[job_id].status == 'Cancelling':
            self._contracts.pop(job_id)
            self._finish(job_id, False, 'Cancelled before preparation.', cancelled=True)
            return
        try:
            runner = self._runner_factory(self, results_dir=self.results_dir,
                                          contract=self._contracts.pop(job_id))
            self._runners[job_id] = runner
            runner.phase_changed.connect(lambda phase, key=job_id: self._phase(key, phase))
            runner.status_changed.connect(lambda message, key=job_id: self._status(key, message))
            runner.log_received.connect(lambda stream, text, key=job_id: self._log(key, stream, text))
            runner.run_finished.connect(lambda ok, message, key=job_id: self._finish(key, ok, message))
            if self._jobs[job_id].status == 'Cancelling':
                self._finish(job_id, False, 'Cancelled before preparation.', cancelled=True)
            else:
                runner.start_smoke_test(dict(self._jobs[job_id].configuration))
        except Exception as error:
            # A failed execution context must not strand its slot or neighbours.
            self._finish(job_id, False, str(error))

    def _phase(self, job_id, phase):
        if self._live(job_id) and self._jobs[job_id].status == 'Running':
            self._change(job_id, phase=phase, **self._paths(job_id))

    def _status(self, job_id, message):
        if self._live(job_id) and self._jobs[job_id].status == 'Running':
            self._change(job_id, message=message, **self._paths(job_id))

    def _log(self, job_id, stream, text):
        if not self._live(job_id):
            return
        chunk = text[-LOG_TAIL_LIMIT:]
        job = self._jobs[job_id]
        tail = (job.log_tail + '[' + stream + '] ' + chunk)[-LOG_TAIL_LIMIT:]
        # Sanitize before clipping or adding stream labels. Each stream has its
        # own carry because stderr can arrive in the middle of a stdout escape.
        key = job_id, stream
        display, pending = strip_terminal_formatting(self._log_fragments.pop(key, '') + text)
        if pending:
            self._log_fragments[key] = pending
        display_tail = job.display_log_tail
        if display:
            if self._last_log_stream.get(job_id) != stream:
                separator = '\n' if display_tail and not display_tail.endswith('\n') else ''
                display = f'{separator}[{stream}] {display}'
                self._last_log_stream[job_id] = stream
            display_tail = (display_tail + display)[-LOG_TAIL_LIMIT:]
        self._change(job_id, log_tail=tail, display_log_tail=display_tail)
        self.job_log.emit(job_id, stream, chunk)

    def _finish(self, job_id, success, message, *, cancelled=False):
        if not self._live(job_id) or job_id in self._finalizing:
            return
        self._finalizing.add(job_id)
        runner = self._runners.get(job_id)
        cancelled = cancelled or (runner is not None and runner.cancelled)
        self._change(job_id, phase='Finalization', **self._paths(job_id))
        root = self._jobs[job_id].workspace_root
        saved = read_saved_run(root, include_report_candidates=True) if success and root is not None else None
        if success and saved is None:
            success = False
            message += ' | Saved result is not eligible for visualization.'
        for stream in ('stdout', 'stderr'):
            self._log_fragments.pop((job_id, stream), None)
        self._last_log_stream.pop(job_id, None)
        job = self._change(job_id, status='Completed' if success else 'Cancelled' if cancelled else 'Failed',
                           phase='Finished', finished_at=_now(), execution_finished=monotonic(), saved_result=saved,
                           message=message, error=None if success or cancelled else message,
                           invalid_report=getattr(runner, 'invalid_report', None) if not cancelled else None)
        self.job_finished.emit(job_id, job)
        # Keep capacity through every terminal observer and the runner's return.
        QTimer.singleShot(0, lambda key=job_id: self._release(key))

    def _release(self, job_id):
        if job_id not in self._active:
            return
        runner = self._runners.get(job_id)
        if runner is not None and not runner.is_settled:
            QTimer.singleShot(20, lambda key=job_id: self._release(key))
            return
        self._active.remove(job_id)
        self._finalizing.discard(job_id)
        if self._queue:
            QTimer.singleShot(0, self._dispatch)
        self._notify_busy()
