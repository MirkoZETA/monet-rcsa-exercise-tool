from datetime import datetime, timedelta
import json
from unicodedata import normalize

from PyQt6.QtCore import QItemSelection, QItemSelectionModel, QSignalBlocker, Qt
from PyQt6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit,
    QPlainTextEdit, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from monet_gui.application.saved_runs import SavedRun
from monet_gui.ui.active_runs_table import saved_parameter_display
from monet_gui.ui.theme import (SelectionComboBox, resize_for_screen, set_dialog_spacing, style_dialog_buttons,
                               style_form_fields, style_heading, style_run_table, style_text)


class _CreatedItem(QTableWidgetItem):
    def __init__(self, value):
        created = datetime.fromisoformat(value)
        # Legacy records without an offset have no recoverable time zone.
        # Use UTC for ordering them consistently on every computer.
        self.instant = (
            timedelta(days=created.toordinal(), hours=created.hour, minutes=created.minute,
                      seconds=created.second, microseconds=created.microsecond)
            - (created.utcoffset() or timedelta())
        )
        offset = created.strftime("%z")
        text = created.strftime("%Y-%m-%d %H:%M:%S")
        super().__init__(f"{text} {offset}" if offset else text)
        self.setToolTip(value)

    def __lt__(self, other):
        return self.instant < other.instant


class SavedRunsDialog(QDialog):
    def __init__(self, runs: list[SavedRun], parent=None, *, contract=None):
        super().__init__(parent)
        self.setWindowTitle("Add Existing Run")
        layout = QVBoxLayout(self)
        set_dialog_spacing(layout)

        self.search = QLineEdit(self)
        self.search.setPlaceholderText("Name, Run ID or parameters")
        self.search.setClearButtonEnabled(True)
        search_label = QLabel("&Search", self)
        search_label.setBuddy(self.search)
        search_row = QHBoxLayout()
        search_row.addWidget(search_label)
        search_row.addWidget(self.search, 1)
        layout.addLayout(search_row)

        self.topology_filter = SelectionComboBox(self)
        self.topology_filter.setSizeAdjustPolicy(
            SelectionComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.topology_filter.setMinimumContentsLength(18)
        self.topology_filter.addItem("All networks")
        network_label = QLabel("&Network", self)
        network_label.setBuddy(self.topology_filter)
        self.order = SelectionComboBox(self)
        self.order.addItems(["Newest first", "Oldest first"])
        style_form_fields(self.search, self.topology_filter, self.order)
        order_label = QLabel("Created &order", self)
        order_label.setBuddy(self.order)
        filters = QHBoxLayout()
        for widget in (network_label, self.topology_filter, order_label, self.order):
            filters.addWidget(widget)
        filters.addStretch()
        layout.addLayout(filters)

        self.table = QTableWidget(len(runs), 5, self)
        self.table.setAccessibleName("Saved runs")
        self.table.setHorizontalHeaderLabels(["Display Name", "Network", "K", "Created", "Other Parameters"])
        style_run_table(self.table)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setWordWrap(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().hide()
        for column, width in enumerate((175, 145, 42, 170, 230)):
            self.table.setColumnWidth(column, width)

        parameters = {parameter["id"]: parameter for parameter in contract.parameters} if contract else {}
        topology_id = contract.topology_parameter()["id"] if contract else "network"
        networks = set()
        for row, run in enumerate(runs):
            name = run.display_name
            recorded = run.metadata["parameters"]
            selections = run.parameters
            values = {}
            for key in dict.fromkeys((*selections, *recorded)):
                value = selections[key] if key in selections else recorded[key]
                if key in parameters and run.metadata.get("backend_image") == contract.docker_image:
                    label = parameters[key]["label"]
                    value, _ = saved_parameter_display(run, parameters[key], contract)
                else:
                    label = key
                values[key] = (label, str(value))
            network = values.get(topology_id, ("Network", ""))[1]
            k = values.get("k", ("K", "—"))[1]
            if network:
                networks.add(network)
            other = [f"{label}: {value}" for key, (label, value) in values.items()
                     if key not in (topology_id, "k") and parameters.get(key, {}).get("type") != "runtime_path"]
            summary = " · ".join(other)
            core = f"Network: {network or '—'} · K: {k}"
            runtime = [f"{label}: {value}" for key, (label, value) in values.items()
                       if parameters.get(key, {}).get("type") == "runtime_path"]
            identity = [f"Run ID: {run.run_id}", f"Created: {run.created_at}", str(run.directory)]
            raw = []
            for key, heading in (("parameter_selections", "Recorded selections"),
                                 ("parameters", "Recorded arguments")):
                if isinstance(run.metadata.get(key), dict):
                    raw.extend(("", heading, json.dumps(run.metadata[key], ensure_ascii=False, indent=2)))
            details = [name, core, *other, *runtime, "", *identity, *raw]
            query_text = normalize("NFKC", " ".join([name, run.run_id, core, *other, *runtime, *raw])).casefold()
            items = (QTableWidgetItem(name), QTableWidgetItem(network or "—"), QTableWidgetItem(k),
                     _CreatedItem(run.created_at), QTableWidgetItem(summary or "—"))
            items[0].setData(Qt.ItemDataRole.UserRole, (run, network, query_text, "\n".join(details)))
            for column, item in enumerate(items):
                self.table.setItem(row, column, item)

        for network in sorted(networks, key=lambda value: (value.casefold(), value)):
            self.topology_filter.addItem(network, network)
        layout.addWidget(self.table, 3)

        details_label = QLabel("Run &details", self)
        style_heading(details_label)
        self.details = QPlainTextEdit(self)
        self.details.setAccessibleName("Run details")
        self.details.setReadOnly(True)
        details_label.setBuddy(self.details)
        layout.addWidget(details_label)
        layout.addWidget(self.details, 2)

        self.selection_count = QLabel(self)
        style_text(self.selection_count, 'muted')
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, parent=self)
        self.add_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.add_button.setText("Add Selected")
        style_dialog_buttons(self.buttons, self.add_button)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        footer = QHBoxLayout()
        footer.addWidget(self.selection_count, 1)
        footer.addWidget(self.buttons)
        layout.addLayout(footer)

        self._shown_count = len(runs)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.currentCellChanged.connect(self._selection_changed)
        self.search.textChanged.connect(self._filter)
        self.topology_filter.currentIndexChanged.connect(self._filter)
        self.order.currentIndexChanged.connect(self._sort)
        self._sort()
        resize_for_screen(self, 920, 535)
        self.search.setFocus()

    def _row_data(self, row):
        return self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)

    def _visible_selection(self):
        return sorted(index.row() for index in self.table.selectionModel().selectedRows()
                      if not self.table.isRowHidden(index.row()))

    def selected_runs(self) -> list[SavedRun]:
        return [self._row_data(row)[0] for row in self._visible_selection()]

    def _sort(self):
        order = Qt.SortOrder.AscendingOrder if self.order.currentIndex() else Qt.SortOrder.DescendingOrder
        with QSignalBlocker(self.table):
            self.table.sortItems(3, order)
        self._filter()

    def _filter(self):
        terms = normalize("NFKC", self.search.text()).casefold().split()
        network = self.topology_filter.currentData()
        shown = 0
        for row in range(self.table.rowCount()):
            _, topology, query_text, _ = self._row_data(row)
            visible = (network is None or topology == network) and all(term in query_text for term in terms)
            self.table.setRowHidden(row, not visible)
            shown += visible
        self._shown_count = shown
        self._selection_changed()
        selected = self._visible_selection()
        if selected:
            current = self.table.currentRow()
            row = current if current in selected else selected[0]
            self.table.scrollToItem(self.table.item(row, 0), QAbstractItemView.ScrollHint.PositionAtCenter)
        else:
            self.table.scrollToTop()

    def _selection_changed(self):
        selection = self.table.selectionModel()
        hidden = QItemSelection()
        rows = []
        for index in selection.selectedRows():
            if self.table.isRowHidden(index.row()):
                hidden.select(index, index)
            else:
                rows.append(index.row())
        if not hidden.isEmpty():
            # Select All and extended ranges can include hidden model rows.
            with QSignalBlocker(self.table):
                selection.select(hidden, QItemSelectionModel.SelectionFlag.Deselect
                                 | QItemSelectionModel.SelectionFlag.Rows)
        self.add_button.setEnabled(bool(rows))
        self.selection_count.setText(f"{len(rows)} selected · {self._shown_count} shown")
        current = self.table.currentRow()
        row = current if current in rows else min(rows) if rows else None
        if row is not None:
            text = self._row_data(row)[3]
        elif self._shown_count:
            text = 'Select a run to see its recorded parameters.'
        else:
            text = 'No saved runs match the current filters.' if self.table.rowCount() else 'No saved runs available.'
        if text != self.details.toPlainText():
            self.details.setPlainText(text)
