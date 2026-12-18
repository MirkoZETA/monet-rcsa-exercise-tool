"""Contract-driven parameter display and appearance editing."""

import json
import unicodedata
from dataclasses import replace

from PyQt6.QtCore import QItemSelectionModel, QSignalBlocker, QSize, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QContextMenuEvent, QDesktopServices, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PyQt6.QtWidgets import (
    QAbstractItemView, QColorDialog, QHeaderView, QMenu, QMessageBox,
    QTableWidget, QTableWidgetItem,
)

from monet_gui.application.active_runs import ActiveRuns, RunAppearance
from monet_gui.application.simulation_config import parameter_order
from monet_gui.application.saved_runs import SavedRun
from monet_gui.application.simulation_jobs import SimulationJob
from monet_gui.backend_contract import BackendContract
from monet_gui.ui.theme import CONTROL_BORDER, style_run_table


def saved_parameter_display(run: SavedRun, parameter: dict, contract: BackendContract) -> tuple[str, str]:
    identifier = parameter["id"]
    selections = run.metadata.get("parameter_selections")
    has_selection = isinstance(selections, dict) and identifier in selections
    recorded = run.metadata.get("parameters", {})
    values = selections if has_selection else recorded
    if identifier not in values:
        return "—", "Not recorded; no current default has been substituted."
    value = values[identifier]
    text = str(value)
    if parameter["type"] != "choice":
        return text, "Recorded value."

    # Historical tokens/IDs may have different meanings. Never infer a backend
    # version or interpret a positional argument using today's parameter order.
    if run.metadata.get("backend_image") == contract.docker_image:
        field = "id" if has_selection else "token"
        for choice in parameter["choices"]:
            if value == choice[field]:
                if has_selection and identifier in recorded and recorded[identifier] != choice["token"]:
                    break
                return choice["label"], f"Recorded {field}: {value}; mapped using the current contract."
    return text, "Raw recorded value; its choice label could not be reliably mapped with the current contract."


class ActiveRunsTable(QTableWidget):
    name_validation_message = pyqtSignal(str)
    rows_changed = pyqtSignal()

    def __init__(self, active_runs: ActiveRuns, contract: BackendContract, parent=None, *, job_manager=None):
        super().__init__(parent)
        self.active_runs = active_runs
        self.contract = contract
        self.job_manager = job_manager
        self._keys = ()
        self._order = []
        self._job_appearances = {}
        self._registered_jobs = set()
        self._hidden_jobs = set()
        self._job_states = {}
        self.parameters = [p for p in sorted(contract.parameters, key=parameter_order)
                           if p["type"] != "runtime_path" and p.get("visible", True)]
        self._rows: tuple[SavedRun | SimulationJob, ...] = ()
        self.setColumnCount(4 + len(self.parameters))
        self.setHorizontalHeaderLabels(["View", "Color", "Display Name", "Status"]
                                       + [p["label"] for p in self.parameters])
        style_run_table(self)
        self.setIconSize(QSize(12, 12))
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                             | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.setSortingEnabled(False)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.setColumnWidth(0, 65)
        self.setColumnWidth(1, 90)
        self.setColumnWidth(2, 200)
        self.setColumnWidth(3, 150)
        for column, parameter in enumerate(self.parameters, start=4):
            self.horizontalHeaderItem(column).setToolTip(parameter["description"])
            self.setColumnWidth(column, 150)
        self.itemChanged.connect(self._edit_item)
        self.cellDoubleClicked.connect(self._show_status_details)
        self.cellDoubleClicked.connect(self._choose_color)
        self._menu_shortcuts = [QShortcut(QKeySequence(key), self) for key in ('Shift+F10', 'Menu')]
        for shortcut in self._menu_shortcuts:
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(self._keyboard_row_menu)
        active_runs.changed.connect(self.refresh)
        if job_manager is not None:
            job_manager.job_added.connect(lambda _: self.refresh())
            job_manager.job_changed.connect(self._job_changed)
        self.refresh()

    def contextMenuEvent(self, event):
        if event.reason() == QContextMenuEvent.Reason.Keyboard:
            self._keyboard_row_menu()
        else:
            self._show_row_menu(self.indexAt(event.pos()).row(), event.globalPos())
        event.accept()

    def _keyboard_row_menu(self):
        index = self.currentIndex()
        if index.isValid():
            self.scrollTo(index)
            position = self.viewport().mapToGlobal(self.visualRect(index).center())
            self._show_row_menu(index.row(), position)

    def _run_directory(self, key):
        if key not in self._keys:
            return None
        entry = self._rows[self._keys.index(key)]
        if isinstance(entry, SavedRun):
            directory = entry.directory
        else:
            # The job can allocate its workspace while the table remains unchanged.
            directory = self.job_manager.job(entry.job_id).workspace_root
        try:
            return directory if directory is not None and directory.is_dir() else None
        except OSError:
            return None

    def _show_row_menu(self, row, position):
        if not 0 <= row < len(self._keys):
            return
        key = self._keys[row]
        menu = QMenu(self)
        action = menu.addAction('Open Simulation Folder')
        action.setEnabled(self._run_directory(key) is not None)
        menu.setToolTipsVisible(True)
        if not action.isEnabled():
            action.setToolTip('The simulation folder is currently unavailable.')
        chosen = menu.exec(position)
        menu.deleteLater()
        if chosen is action:
            self._open_simulation_folder(key)

    def _open_simulation_folder(self, key):
        directory = self._run_directory(key)
        if directory is None:
            QMessageBox.warning(self, 'Open Simulation Folder', 'The simulation folder is no longer available.')
        elif not QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory.absolute()))):
            QMessageBox.warning(self, 'Open Simulation Folder', 'The desktop could not open the simulation folder.')

    def _job_changed(self, key, job):
        state = (job.status, job.phase, job.message)
        if self._job_states.get(key) != state:
            self._job_states[key] = state
            self.refresh()

    @staticmethod
    def _name_key(name):
        return unicodedata.normalize("NFKC", name.strip()).casefold()

    def validate_name(self, name, *, run=None, job_id=None):
        name = self.active_runs.validate_display_name(name, run)
        if any(key != job_id and key not in self._registered_jobs
               and key not in self._hidden_jobs
               and self._name_key(appearance.display_name) == self._name_key(name)
               for key, appearance in self._job_appearances.items()):
            raise ValueError("That Display Name is already in the simulation list. Choose a unique name.")
        return name

    def unique_name(self, base, *, job_id=None):
        name, number = base, 2
        while True:
            try:
                return self.validate_name(name, job_id=job_id)
            except ValueError:
                name = f"{base} ({number})"
                number += 1

    def job_appearance(self, job_id):
        return self._job_appearances[job_id]

    def job_display_name(self, job):
        return self.job_appearance(job.job_id).display_name

    def _entries(self):
        jobs = self.job_manager.jobs if self.job_manager is not None else ()
        for job in jobs:
            if job.job_id not in self._job_appearances:
                used = {self.active_runs.appearance(run).color for run in self.active_runs.runs}
                used.update(a.color for key, a in self._job_appearances.items()
                            if key not in self._hidden_jobs and key not in self._registered_jobs)
                color = next((c for c in self.active_runs.PALETTE if c not in used),
                             self.active_runs.PALETTE[len(self._job_appearances) % len(self.active_runs.PALETTE)])
                self._job_appearances[job.job_id] = RunAppearance(
                    self.unique_name(f"Simulation {len(self._job_appearances) + 1}"), color, False)
        owners = {job.saved_result.directory: job for job in jobs if job.saved_result is not None}
        entries = {}
        for run in self.active_runs.runs:
            owner = owners.get(run.directory)
            key = owner.job_id if owner is not None else run.directory
            entries[key] = run
            if owner is not None:
                if run is owner.saved_result:
                    self._job_appearances[key] = self.active_runs.appearance(run)
                self._registered_jobs.add(key)
                self._hidden_jobs.discard(key)
        for job in jobs:
            if job.job_id not in self._registered_jobs and job.job_id not in self._hidden_jobs:
                entries[job.job_id] = job
        self._order.extend(key for key in entries if key not in self._order)
        return [(key, entries[key]) for key in self._order if key in entries]

    def remove_selected(self):
        hidden_job = False
        for index in self.selectionModel().selectedRows():
            row = self._rows[index.row()]
            if isinstance(row, SavedRun):
                # Defer model notifications until the selection has been captured.
                continue
            if row.status in {'Failed', 'Cancelled'}:
                self._hidden_jobs.add(row.job_id)
                hidden_job = True
        runs = self.selected_runs()
        removed = False
        for run in runs:
            if self.active_runs.remove(run):
                removed = True
        if hidden_job and not removed:
            self.refresh()

    def can_remove_selected(self):
        return any(isinstance(self._rows[i.row()], SavedRun)
                   or self._rows[i.row()].status in {'Failed', 'Cancelled'}
                   for i in self.selectionModel().selectedRows())

    def selected_cancellable_job(self) -> SimulationJob | None:
        selected = self.selectionModel().selectedRows()
        if self.job_manager is None or len(selected) != 1:
            return None
        row = self._rows[selected[0].row()]
        if isinstance(row, SimulationJob) and self.job_manager.can_cancel(row.job_id):
            return row
        return None

    def selected_runs(self) -> list[SavedRun]:
        return [self._rows[index.row()] for index in self.selectionModel().selectedRows()
                if isinstance(self._rows[index.row()], SavedRun)]

    def _cell(self, row: int, column: int, text: str, flags, tooltip: str = "") -> QTableWidgetItem:
        item = self.item(row, column)
        if item is None:
            item = QTableWidgetItem()
            self.setItem(row, column, item)
        if item.text() != text:
            item.setText(text)
        if item.flags() != flags:
            item.setFlags(flags)
        if item.toolTip() != tooltip:
            item.setToolTip(tooltip)
        return item

    def _status(self, row, status, flags, detail=""):
        # Qt auto-detects rich text in item tooltips. Display report data as text.
        tooltip = detail.replace("<", "‹").replace(">", "›")
        item = self._cell(row, 3, status, flags, tooltip)
        item.setForeground(QColor("#a32626" if status == "Invalid Data" else "#8a5112")
                           if status in ("Invalid Data", "Validation Deferred") else self.palette().text())

    def _show_status_details(self, row, column):
        if column != 3:
            return
        item = self.item(row, column)
        if item is not None and item.toolTip():
            dialog = QMessageBox(QMessageBox.Icon.Information, item.text(), item.toolTip(),
                                 QMessageBox.StandardButton.Ok, self)
            dialog.setTextFormat(Qt.TextFormat.PlainText)
            dialog.exec()

    def refresh(self) -> None:
        selected = {self._keys[index.row()] for index in self.selectionModel().selectedRows()}
        entries = self._entries()
        with QSignalBlocker(self):
            keys = {key for key, _ in entries}
            for row in reversed(range(len(self._keys))):
                if self._keys[row] not in keys:
                    self.removeRow(row)
            while self.rowCount() < len(entries):
                self.insertRow(self.rowCount())
            self._keys = tuple(key for key, _ in entries)
            self._rows = tuple(entry for _, entry in entries)
            self.clearSelection()
            flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
            for row, run in enumerate(self._rows):
                key = self._keys[row]
                if not isinstance(run, SavedRun):
                    appearance = self._job_appearances[key]
                    visible = self._cell(row, 0, "", Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable,
                                         "Available after successful completion.")
                    visible.setCheckState(Qt.CheckState.Unchecked)
                    self._color_cell(row, appearance.color, flags)
                    self._cell(row, 2, appearance.display_name, flags | Qt.ItemFlag.ItemIsEditable)
                    if run.invalid_report:
                        self._status(row, "Invalid Data", flags, run.invalid_report)
                    else:
                        self._status(row, run.status, flags, f"{run.phase}\n{run.message[:900]}")
                    for column, parameter in enumerate(self.parameters, start=4):
                        value = run.configuration.get(parameter['id'], '—')
                        text = next((choice['label'] for choice in parameter.get('choices', [])
                                     if choice['id'] == value), str(value))
                        self._cell(row, column, text, flags)
                    if key in selected:
                        self.selectionModel().select(self.model().index(row, 0),
                                                     QItemSelectionModel.SelectionFlag.Select
                                                     | QItemSelectionModel.SelectionFlag.Rows)
                    continue
                appearance = self.active_runs.appearance(run)
                ready = self.active_runs.is_ready(run)
                view_flags = (flags if ready else Qt.ItemFlag.ItemIsSelectable) | Qt.ItemFlag.ItemIsUserCheckable
                visible = self._cell(row, 0, "", view_flags,
                                     "Available after scientific validation." if not ready else "")
                visible.setCheckState(Qt.CheckState.Checked if ready and appearance.visible else Qt.CheckState.Unchecked)
                self._color_cell(row, appearance.color, flags)
                details = _recorded_parameters(run)
                self._cell(row, 2, appearance.display_name, flags | Qt.ItemFlag.ItemIsEditable,
                           f"Run ID: {run.run_id}\nCreated: {run.created_at}\n{run.directory}\n{details}")
                state = self.active_runs.admission(run)
                self._status(row, state.status if state else "Completed", flags, state.detail if state else "")
                for column, parameter in enumerate(self.parameters, start=4):
                    text, tooltip = saved_parameter_display(run, parameter, self.contract)
                    self._cell(row, column, text, flags, tooltip)
                if key in selected:
                    self.selectionModel().select(self.model().index(row, 0),
                                                 QItemSelectionModel.SelectionFlag.Select
                                                 | QItemSelectionModel.SelectionFlag.Rows)
        self.itemSelectionChanged.emit()
        self.rows_changed.emit()

    def _edit_item(self, item: QTableWidgetItem) -> None:
        run = self._rows[item.row()]
        if not isinstance(run, SavedRun):
            if item.column() == 2:
                try:
                    name = self.validate_name(item.text(), job_id=run.job_id)
                    self._job_appearances[run.job_id] = replace(
                        self._job_appearances[run.job_id], display_name=name)
                    self.name_validation_message.emit("")
                except ValueError as error:
                    self.name_validation_message.emit(str(error))
                self.refresh()
            return
        if item.column() == 0:
            self.active_runs.set_visible(run, item.checkState() == Qt.CheckState.Checked)
        elif item.column() == 2:
            try:
                name = self.validate_name(item.text(), run=run, job_id=self._keys[item.row()])
                changed = name != self.active_runs.appearance(run).display_name
                if changed:
                    run.save_display_name(name)
                    self.active_runs.set_display_name(run, name, validate_unique=True)
                self.name_validation_message.emit("")
            except ValueError as error:
                self.name_validation_message.emit(str(error))
                changed = False
            except OSError as error:
                self.name_validation_message.emit(f"Display name was not saved. {error}")
                changed = False
            if not changed:
                # Restore trimmed text or the previous valid name on a no-op/error.
                self.refresh()

    def _color_cell(self, row, color, flags):
        previous = self.item(row, 1)
        needs_swatch = previous is None or previous.text() != color or previous.icon().isNull()
        item = self._cell(row, 1, color, flags, "Double-click to choose a simulation color.")
        if not needs_swatch:
            return
        icon = QIcon()
        for scale in (1, 2, 3, 4):
            swatch = QPixmap(12 * scale, 12 * scale)
            swatch.setDevicePixelRatio(scale)
            swatch.fill(QColor(CONTROL_BORDER))
            painter = QPainter(swatch)
            painter.fillRect(1, 1, 10, 10, QColor(color))
            painter.end()
            icon.addPixmap(swatch)
        item.setIcon(icon)

    def _choose_color(self, row: int, column: int) -> None:
        if column != 1:
            return
        run = self._rows[row]
        appearance = (self.active_runs.appearance(run) if isinstance(run, SavedRun)
                      else self._job_appearances[run.job_id])
        color = QColorDialog.getColor(QColor(appearance.color),
                                      self, "Choose simulation color")
        if color.isValid():
            if isinstance(run, SavedRun):
                self.active_runs.set_color(run, color.name())
            else:
                self._job_appearances[run.job_id] = replace(appearance, color=color.name())
                self.refresh()


def _recorded_parameters(run: SavedRun) -> str:
    """Keep all recorded information, including unknown parameters, in the tooltip."""
    return "Recorded parameters: " + json.dumps(
        {"parameters": run.metadata.get("parameters"),
         "parameter_selections": run.metadata.get("parameter_selections")},
        ensure_ascii=False,
    )
