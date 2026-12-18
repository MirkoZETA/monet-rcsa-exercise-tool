"""One revision-based scheduler for open scientific plots; no scientific calculations."""

from copy import deepcopy
from dataclasses import dataclass
from PyQt6 import sip
from PyQt6.QtCore import QObject, QTimer, pyqtSlot


def excluded_details(selection, active_runs):
    return [f"{active_runs.appearance(run).display_name} ({run.run_id}): {reason}"
            for run, reason in selection.excluded]


def labelled_notes(notes, labels):
    """Format cached (run, reason) diagnostics with current legend labels."""
    return [f"{labels[run.directory]}: {reason}" for run, reason in notes]


@dataclass
class _Processed:
    data: int = -1
    appearance: int = -1
    address: int = 0


class PlotRefreshCoordinator(QObject):
    """Panels implement refresh() and refresh_appearance(); the coordinator owns timing.

    Registration renders the new panel once before it enters the tab widget.
    Changes coalesce in one zero-delay timer. Tab activation synchronously brings
    only that panel current. Network and gallery widgets are never registered.
    """

    def __init__(self, active_runs, tabs, parent=None):
        super().__init__(parent)
        self.active_runs = active_runs
        self.tabs = tabs
        self.data_revision = 0
        self.appearance_revision = 0
        self._snapshot = self._state()
        self._panels = {}
        self._active = None
        self._updating = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._refresh_active)
        active_runs.changed.connect(self._invalidate)
        tabs.currentChanged.connect(self._tab_changed)

    def _state(self):
        runs = self.active_runs.runs
        # Metadata is a read-only JSON snapshot. Copying it also detects a caller
        # emitting changed after a relevant metadata edit, without touching CSVs.
        data = (bool(runs), tuple((run.directory, id(run), deepcopy(run.metadata))
                                  for run in self.active_runs.visible_runs),
                tuple((id(run), self.active_runs.admission(run).detail)
                      for run in runs if self.active_runs.appearance(run).visible
                      and not self.active_runs.is_ready(run) and self.active_runs.admission(run) is not None))
        appearance = tuple((run.directory, self.active_runs.appearance(run).display_name,
                            self.active_runs.appearance(run).color) for run in runs)
        return data, appearance

    @property
    def registered_panels(self):
        return tuple(self._panels)

    def is_dirty(self, panel):
        state = self._panels.get(panel)
        return state is not None and (state.data != self.data_revision or
                                      state.appearance != self.appearance_revision)

    def sync_selection(self):
        """Close the gap before queued UI updates when freshness changes during export."""
        self._invalidate()

    def register(self, panel):
        if panel in self._panels or not callable(getattr(panel, 'refresh', None)):
            return
        state = _Processed()
        state.address = sip.unwrapinstance(panel)
        self._panels[panel] = state
        panel.destroyed.connect(self._destroyed)
        try:
            if not self.active_runs.recheck():
                self._invalidate()
            self._update(panel)
        except Exception:
            self.unregister(panel)
            raise

    def unregister(self, panel):
        state = self._panels.pop(panel, None)
        if state is not None:
            panel.destroyed.disconnect(self._destroyed)
        if self._active is panel:
            self._active = None
            self._timer.stop()

    @pyqtSlot(QObject)
    def _destroyed(self, obj):
        # A QObject-bound slot is automatically disconnected if the coordinator
        # dies first. Use the native address because destroyed may pass a fresh
        # QObject wrapper rather than the original QWidget wrapper.
        address = sip.unwrapinstance(obj)
        panels = getattr(self, '_panels', {})
        for panel in tuple(panels):
            if panels[panel].address == address:
                panels.pop(panel)
                if self._active is panel:
                    self._active = None
                break

    def _invalidate(self):
        snapshot = self._state()
        if snapshot[0] != self._snapshot[0]:
            self.data_revision += 1
        if snapshot[1] != self._snapshot[1]:
            self.appearance_revision += 1
        self._snapshot = snapshot
        if self._active is not None and self.is_dirty(self._active):
            self._timer.start(0)

    def resources_changed(self):
        """Reconsider prepared selections after an asynchronous resource result."""
        self.data_revision += 1
        if self._active is not None:
            self._timer.start(0)

    def invalidate_panel(self, panel):
        state = self._panels.get(panel)
        if state is not None:
            state.data = -1
            if panel is self._active:
                self._timer.start(0)

    def _tab_changed(self, _index):
        panel = self.tabs.currentWidget()
        self._active = panel if panel in self._panels else None
        self._timer.stop()
        self._refresh_active()

    def _refresh_active(self):
        if self._active is not None:
            if not self.active_runs.recheck():
                self._invalidate()
            check_sources = getattr(self._active, 'sources_current', None)
            if (check_sources is not None and self._panels[self._active].data == self.data_revision
                    and not check_sources()):
                self.invalidate_panel(self._active)
            self._update(self._active)

    def _update(self, panel):
        if self._updating or not self.is_dirty(panel):
            return
        state = self._panels[panel]
        data_revision, appearance_revision = self.data_revision, self.appearance_revision
        self._updating = True
        try:
            if state.data != data_revision:
                panel.refresh()
            else:
                appearance = getattr(panel, 'refresh_appearance', panel.refresh)
                appearance()
            # Stamp the revision actually processed, not a newer reentrant change.
            if self._panels.get(panel) is state:
                state.data, state.appearance = data_revision, appearance_revision
        finally:
            self._updating = False
        if self._active is not None and self.is_dirty(self._active):
            self._timer.start(0)
