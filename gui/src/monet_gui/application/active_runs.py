"""Ordered run selection and session appearance for the visualization views."""

import re
import unicodedata
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path

from PyQt6.QtCore import QCoreApplication, QObject, QThread, QTimer, pyqtSignal, pyqtSlot

from monet_gui.application.normalized_reports import (
    ScientificAdmission, check_report_signatures, validate_scientific_run,
)
from monet_gui.application.result_reader import ResultReadError
from monet_gui.application.saved_runs import SavedRun


@dataclass(frozen=True)
class RunAppearance:
    display_name: str
    color: str
    visible: bool = True


class _AdmissionWorker(QThread):
    def __init__(self, run, request, contract, resolver):
        app = QCoreApplication.instance()
        super().__init__(app)
        self.saved_run = run
        self.request = request
        self.contract = contract
        self.resolver = resolver
        self.result = ScientificAdmission('Validation Deferred', 'Scientific validation did not complete.')

    def run(self):
        try:
            self.result = validate_scientific_run(self.saved_run, self.contract, self.resolver,
                                                  interrupted=self.isInterruptionRequested)
        except Exception as error:
            self.result = ScientificAdmission('Validation Deferred',
                                              f'Scientific validation could not complete: {error}'[:900])


class ActiveRuns(QObject):
    changed = pyqtSignal()
    scientific_discarded = pyqtSignal(object)
    topology_needed = pyqtSignal(str)
    PALETTE = ("#0072b2", "#d55e00", "#009e73", "#cc79a7",
               "#e69f00", "#56b4e9", "#f0e442", "#333333")

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._runs: dict[Path, SavedRun] = {}
        self._appearances: dict[Path, RunAppearance] = {}
        self._admissions: dict[Path, ScientificAdmission] = {}
        self._requests = {}
        self._queue = deque()
        self._worker = None
        self._closed = False
        self._dispatch = QTimer(self)
        self._dispatch.setSingleShot(True)
        self._dispatch.timeout.connect(self._start_next)
        self._notify = QTimer(self)
        self._notify.setSingleShot(True)
        self._notify.timeout.connect(self.changed.emit)
        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.close_admission)

    def configure_admission(self, contract, resolver):
        self._contract = contract
        self._resolver = resolver

    @property
    def runs(self) -> tuple[SavedRun, ...]:
        """The ordered selection shared by Network and the scientific plots."""
        return tuple(self._runs.values())

    @property
    def visible_runs(self) -> tuple[SavedRun, ...]:
        return tuple(run for run in self.runs if self.is_ready(run) and self.appearance(run).visible)

    def admission(self, run: SavedRun) -> ScientificAdmission | None:
        return self._admissions.get(run.directory)

    def is_ready(self, run: SavedRun) -> bool:
        state = self.admission(run)
        return self._runs.get(run.directory) is run and (state is None or state.data is not None)

    def scientific_data(self, run: SavedRun, *, fresh=False):
        if not self.is_ready(run):
            raise ResultReadError('Simulation is no longer scientifically eligible.')
        state = self.admission(run)
        if fresh and state is not None and not self.recheck((run,)):
            raise ResultReadError(self.admission(run).detail)
        return None if state is None else state.data

    def _check_current(self, run, data):
        data.check_current(run)
        if self._resolver.cached(data.topology_id) is not data.topology:
            raise ResultReadError('The verified topology changed.')

    def check_current(self, run):
        """Check a contributing snapshot without changing workspace admission."""
        data = self.scientific_data(run)
        if data is None:
            run.check_current(reports=True)
        else:
            self._check_current(run, data)

    def recheck(self, runs=None):
        """Invalidate changed snapshots at interaction boundaries. Coalesce UI updates."""
        current = True
        for run in self.visible_runs if runs is None else runs:
            if not self.is_ready(run):
                current = False
                continue
            state = self.admission(run)
            if state is None:
                continue
            try:
                self._check_current(run, state.data)
            except (OSError, ResultReadError) as error:
                self._admissions[run.directory] = ScientificAdmission(
                    'Validation Deferred', f'{error}\nRemove and re-import the simulation after checking its reports.'[:900])
                self.scientific_discarded.emit(run)
                self._notify.start(0)
                current = False
        return current

    def _enqueue(self, run):
        request = object()
        self._admissions[run.directory] = ScientificAdmission('Validating', 'Checking required scientific reports…')
        self._requests[run.directory] = request
        self._queue.append((run, request))
        self._dispatch.start(0)

    def _start_next(self):
        if self._closed or self._worker is not None:
            return
        while self._queue:
            run, request = self._queue.popleft()
            if self._requests.get(run.directory) is request:
                self._worker = _AdmissionWorker(run, request, self._contract, self._resolver)
                self._worker.finished.connect(self._admission_finished)
                self._worker.finished.connect(self._worker.deleteLater)
                self._worker.start()
                return

    @pyqtSlot()
    def _admission_finished(self):
        worker = self.sender()
        if worker is not self._worker:
            return
        self._worker = None
        run = worker.saved_run
        if not self._closed and self._requests.get(run.directory) is worker.request:
            self._requests.pop(run.directory)
            state = worker.result
            try:
                if state.data is not None:
                    self._check_current(run, state.data)
                elif state.invalid_signatures:
                    check_report_signatures(run, state.invalid_signatures)
            except (OSError, ResultReadError) as error:
                state = ScientificAdmission('Validation Deferred', str(error)[:900])
            self._admissions[run.directory] = state
            self.changed.emit()
            if state.pending_topology is not None:
                self.topology_needed.emit(state.pending_topology)
        self._start_next()

    def topology_prepared(self, topology_id, error):
        changed = False
        for run in self.runs:
            state = self.admission(run)
            if state is not None and state.pending_topology == topology_id:
                if error:
                    self._admissions[run.directory] = replace(
                        state, detail=f'Topology {topology_id}: {error}\nUse View → Retry Plot Resources.'[:900])
                else:
                    self._enqueue(run)
                changed = True
        if changed:
            self.changed.emit()

    @pyqtSlot()
    def close_admission(self):
        if self._closed:
            return
        self._closed = True
        self._dispatch.stop()
        self._notify.stop()
        self._queue.clear()
        self._requests.clear()
        worker = self._worker
        if worker is not None:
            # This slot owns shutdown for the current worker. A per-worker
            # aboutToQuit callback can outlive that worker's C++ object.
            worker.requestInterruption()
            worker.wait()

    def appearance(self, run: SavedRun) -> RunAppearance:
        """Read-only session state. Use setters to update it and notify views."""
        return self._appearances[run.directory]

    def validate_display_name(self, name: str, run: SavedRun | None = None) -> str:
        """Validate a user assignment; legacy session state can remain readable."""
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Display names must not be empty.")
        name = name.strip()
        if run is not None and run.directory in self._appearances:
            if name == self.appearance(run).display_name:
                return name  # An unchanged legacy duplicate is a valid no-op.
        def key(value):
            return unicodedata.normalize("NFKC", value.strip()).casefold()
        if any((run is None or directory != run.directory)
               and key(appearance.display_name) == key(name)
               for directory, appearance in self._appearances.items()):
            raise ValueError("That Display Name is already active. Choose a unique name "
                             "(ignoring case, surrounding whitespace and Unicode variants).")
        return name

    def set_display_name(self, run: SavedRun, name: str, *, validate_unique: bool = False) -> bool:
        """Assign session appearance; GUI edits validate, legacy restoration may not."""
        if validate_unique:
            name = self.validate_display_name(name, run)
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Display names must not be empty.")
        return self._update(run, display_name=name.strip())

    def set_color(self, run: SavedRun, color: str) -> bool:
        return self._update(run, color=self._validated_color(color))

    @staticmethod
    def _validated_color(color: str) -> str:
        if not isinstance(color, str) or re.fullmatch(r"#[0-9a-fA-F]{6}", color) is None:
            raise ValueError("Colors must use #RRGGBB format.")
        return color.lower()

    def set_visible(self, run: SavedRun, visible: bool) -> bool:
        if type(visible) is not bool:
            raise ValueError("Visibility must be a boolean.")
        if visible and self.is_ready(run):
            self.recheck((run,))
        return self._update(run, visible=visible)

    def _update(self, run: SavedRun, **changes) -> bool:
        current = self.appearance(run)
        updated = replace(current, **changes)
        if updated == current:
            return False
        self._appearances[run.directory] = updated
        self.changed.emit()
        return True

    def add(self, run: SavedRun, *, display_name: str | None = None, color: str | None = None,
            validate: bool = False) -> bool:
        """Register a saved run once, scheduling application candidates before notifying views."""
        key = run.directory
        if run.status != "completed" or key in self._runs:
            return False
        name = (run.display_name if display_name is None
                else self.validate_display_name(display_name))
        if color is None:
            used = {appearance.color for appearance in self._appearances.values()}
            color = next((entry for entry in self.PALETTE if entry not in used),
                         self.PALETTE[len(self._runs) % len(self.PALETTE)])
        else:
            color = self._validated_color(color)
        self._runs[key] = run
        self._appearances[key] = RunAppearance(name, color)
        if validate:
            self._enqueue(run)
        self.changed.emit()
        return True

    def remove(self, run: SavedRun) -> bool:
        """Remove only the selection entry. Saved files are never touched."""
        if self._runs.get(run.directory) is not run:
            return False
        self._runs.pop(run.directory)
        self._appearances.pop(run.directory)
        self._admissions.pop(run.directory, None)
        if self._requests.pop(run.directory, None) is not None:
            self._queue = deque((queued, request) for queued, request in self._queue if queued is not run)
        if self._worker is not None and self._worker.saved_run is run:
            self._worker.requestInterruption()
        self.scientific_discarded.emit(run)
        self.changed.emit()
        return True
