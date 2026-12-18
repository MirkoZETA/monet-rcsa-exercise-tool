"""Nonmodal job history; execution remains owned by JobManager."""
from time import monotonic

from PyQt6.QtCore import Qt, QTimer, QSignalBlocker
from PyQt6.QtGui import QFontDatabase
from PyQt6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QHeaderView,
                             QLabel, QPlainTextEdit, QTableWidget,
                             QTableWidgetItem, QVBoxLayout)
from monet_gui.application.simulation_jobs import strip_terminal_formatting
from monet_gui.ui.theme import (resize_for_screen, set_dialog_spacing, style_dialog_buttons, style_heading,
                               style_run_table, style_text)


class JobsDialog(QDialog):
    def __init__(self, manager, parent=None, *, display_name=None):
        super().__init__(parent)
        self.manager = manager
        self._display_name = display_name or (lambda job: job.job_id)
        self._displayed_log = ''
        self.setWindowTitle('Simulation Diagnostics')
        layout = QVBoxLayout(self)
        set_dialog_spacing(layout)
        self.table = QTableWidget(0, 6, self)
        self.table.setAccessibleName('Simulation jobs')
        self.table.setHorizontalHeaderLabels(['Display Name', 'Configuration', 'Status', 'Phase', 'Started', 'Finished'])
        style_run_table(self.table)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for column, width in enumerate((170, 170, 90, 110, 150, 150)):
            self.table.setColumnWidth(column, width)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().hide()
        self.result_label = QLabel(self)
        style_text(self.result_label, 'muted')
        self.result_label.setWordWrap(True)
        self.result_label.setTextFormat(Qt.TextFormat.PlainText)
        self.result_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse
                                                 | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.elapsed_label = QLabel(self)
        style_heading(self.elapsed_label)
        self.elapsed_label.setToolTip('Time since dispatch, including preparation and finalization.')
        self.log_view = QPlainTextEdit(self)
        self.log_view.setReadOnly(True)
        self.log_view.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.log_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.log_view.setAccessibleName('Recent diagnostic output')
        log_label = QLabel('&Recent output', self)
        log_label.setBuddy(self.log_view)
        style_heading(log_label)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        style_dialog_buttons(close)
        close.rejected.connect(self.reject)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.elapsed_label)
        layout.addWidget(self.result_label)
        layout.addWidget(log_label)
        layout.addWidget(self.log_view, 2)
        layout.addWidget(close)
        resize_for_screen(self, 900, 550)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.timeout.connect(self.refresh)
        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(1000)
        self._elapsed_timer.timeout.connect(self._update_elapsed)
        manager.job_added.connect(self._added)
        manager.job_changed.connect(self.schedule_refresh)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.refresh()

    def _added(self, job_id):
        self.refresh()
        self.table.selectRow(len(self.manager.jobs)-1)

    def schedule_refresh(self, *_):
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
                values = (self._display_name(job), ', '.join(f'{k}={v}' for k, v in job.configuration.items()),
                          job.status, job.phase, job.started_at or '—', job.finished_at or '—')
                for col, value in enumerate(values):
                    item = self.table.item(row, col)
                    if item is None:
                        item = QTableWidgetItem()
                        self.table.setItem(row, col, item)
                    if item.text() != value:
                        item.setText(value)
                        item.setToolTip(value.replace('<', '‹').replace('>', '›'))
                    if col == 0:
                        item.setData(Qt.ItemDataRole.UserRole, job.job_id)
        self._selection_changed()

    def _selection_changed(self):
        job = self.selected_job()
        self._update_elapsed()
        if job is None:
            self.result_label.setText('Select a job to view its outcome and recent output.' if self.manager.jobs
                                      else 'Submitted simulations will appear here.')
            self.log_view.clear()
            self._displayed_log = ''
            return
        text = f'{self._display_name(job)} · Job ID {job.job_id}'
        if job.message:
            message, _ = strip_terminal_formatting(job.message)
            text += f'\n{message}'
        if job.workspace_root is not None:
            text += f'\nResults: {job.workspace_root}'
        self.result_label.setText(text)
        if self._displayed_log != job.display_log_tail:
            self._displayed_log = job.display_log_tail
            self.log_view.setPlainText(self._displayed_log)
            self.log_view.verticalScrollBar().setValue(self.log_view.verticalScrollBar().maximum())

    def _update_elapsed(self):
        job = self.selected_job()
        if job is None:
            text = ''
        else:
            seconds = job.elapsed_seconds(monotonic())
            if seconds is None:
                duration = 'Waiting to start' if job.status == 'Queued' else 'Did not start'
            else:
                minutes, seconds = divmod(seconds, 60)
                hours, minutes = divmod(minutes, 60)
                duration = f'{hours:02}:{minutes:02}:{seconds:02}'
            state = job.status if job.phase == job.status else f'{job.status} · {job.phase}'
            text = f'{state}    |    Execution time: {duration}'
        if text != self.elapsed_label.text():
            self.elapsed_label.setText(text)
        if self.isVisible() and job is not None and job.status in ('Running', 'Cancelling'):
            if not self._elapsed_timer.isActive():
                self._elapsed_timer.start()
        else:
            self._elapsed_timer.stop()

    def showEvent(self, event):
        self.refresh()
        super().showEvent(event)

    def hideEvent(self, event):
        self._refresh_timer.stop()
        self._elapsed_timer.stop()
        super().hideEvent(event)
