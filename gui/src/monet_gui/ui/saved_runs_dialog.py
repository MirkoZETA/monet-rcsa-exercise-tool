from PyQt6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QHeaderView,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from monet_gui.application.saved_runs import SavedRun
from monet_gui.ui.theme import resize_for_screen


class SavedRunsDialog(QDialog):
    def __init__(self, runs: list[SavedRun], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add Existing Run")
        self.runs = runs
        layout = QVBoxLayout(self)
        self.table = QTableWidget(len(runs), 4, self)
        self.table.setHorizontalHeaderLabels(["Display Name", "Run ID", "Created", "Parameters"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(0, 190)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        for row, run in enumerate(runs):
            parameters = ", ".join(f"{key}={value}" for key, value in run.parameters.items())
            for column, text in enumerate((run.display_name, run.run_id, run.created_at, parameters)):
                item = QTableWidgetItem(text)
                item.setToolTip(f"{text}\n{run.directory}\n{parameters}")
                self.table.setItem(row, column, item)
        layout.addWidget(self.table)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        add_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        add_button.setText("Add Selected")
        add_button.setEnabled(False)
        self.table.itemSelectionChanged.connect(
            lambda: add_button.setEnabled(bool(self.table.selectionModel().selectedRows()))
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        resize_for_screen(self, 850, 400)

    def selected_runs(self) -> list[SavedRun]:
        rows = sorted(index.row() for index in self.table.selectionModel().selectedRows())
        return [self.runs[row] for row in rows]
