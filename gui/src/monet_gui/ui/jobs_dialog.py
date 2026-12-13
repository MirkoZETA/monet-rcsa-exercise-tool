"""Nonmodal job history; execution remains owned by JobManager."""
from PyQt6.QtCore import Qt, QTimer, QSignalBlocker
from PyQt6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QHeaderView,
                             QLabel, QPlainTextEdit, QTableWidget,
                             QTableWidgetItem, QVBoxLayout)
from monet_gui.ui.theme import resize_for_screen


class JobsDialog(QDialog):
    def __init__(self, manager, parent=None):
        super().__init__(parent)
        self.manager = manager
        self.setWindowTitle('Simulation Jobs')
        layout = QVBoxLayout(self)
        self.table = QTableWidget(0, 6, self)
        self.table.setHorizontalHeaderLabels(['Job','Configuration','Status','Phase','Started','Completed'])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for column,width in enumerate((140,210,85,115,150,150)):
            self.table.setColumnWidth(column,width)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.result_label = QLabel('Select a job to view its outcome and recent output.',self)
        self.result_label.setWordWrap(True)
        self.result_label.setTextFormat(Qt.TextFormat.PlainText)
        self.log_view = QPlainTextEdit(self)
        self.log_view.setReadOnly(True)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close,self)
        close.rejected.connect(self.reject)
        for widget in (self.table,self.result_label,self.log_view,close):
            layout.addWidget(widget)
        resize_for_screen(self, 900, 550)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.timeout.connect(self.refresh)
        manager.job_added.connect(self._added)
        manager.job_changed.connect(self._schedule)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.refresh()

    def _added(self, job_id):
        self.refresh()
        self.table.selectRow(len(self.manager.jobs)-1)

    def _schedule(self, *_):
        if self.isVisible() and not self._refresh_timer.isActive():
            self._refresh_timer.start(50)

    def selected_job(self):
        row = self.table.currentRow()
        item = self.table.item(row,0) if row >= 0 else None
        return self.manager.job(item.data(Qt.ItemDataRole.UserRole)) if item is not None else None

    def refresh(self):
        self._refresh_timer.stop()
        with QSignalBlocker(self.table):
            self.table.setRowCount(len(self.manager.jobs))
            for row, job in enumerate(self.manager.jobs):
                values = (job.job_id, ', '.join(f'{k}={v}' for k,v in job.configuration.items()),
                          job.status,job.phase,job.started_at or '—',job.finished_at or '—')
                for col,value in enumerate(values):
                    item=self.table.item(row,col)
                    if item is None:
                        item=QTableWidgetItem();self.table.setItem(row,col,item)
                    item.setText(value);item.setToolTip(value)
                    if col==0:item.setData(Qt.ItemDataRole.UserRole,job.job_id)
        self._selection_changed()

    def _selection_changed(self):
        job=self.selected_job()
        if job is None:
            self.log_view.clear()
            return
        text=f'{job.job_id}\n{job.status} — {job.phase}\n{job.message}'
        if job.workspace_root is not None:text+=f'\nResults: {job.workspace_root}'
        self.result_label.setText(text)
        if self.log_view.toPlainText()!=job.log_tail:
            self.log_view.setPlainText(job.log_tail)
            self.log_view.verticalScrollBar().setValue(self.log_view.verticalScrollBar().maximum())

    def showEvent(self,event):
        self.refresh()
        super().showEvent(event)

    def hideEvent(self, event):
        self._refresh_timer.stop()
        super().hideEvent(event)
