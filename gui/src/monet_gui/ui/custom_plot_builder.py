"""One editor for literal simulation CSV reports and chart options."""

from PyQt6.QtCore import Qt, QSignalBlocker
from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QFrame, QHBoxLayout, QLabel,
                             QLineEdit, QScrollArea, QPushButton, QTableWidget,
                             QTableWidgetItem, QVBoxLayout, QWidget)

from monet_gui.application.custom_plot_data import discover_reports, preview_report
from monet_gui.application.custom_plots import (AGGREGATIONS, CHARTS, ORDERS, PERIODS, SCALES, XY_CHARTS,
                                                PlotDefinition, new_plot_id, repair_suggestions, validate_definition)
from monet_gui.application.result_reader import csv_relative_path
from monet_gui.plot_presentation_config import PlotAppearance
from monet_gui.ui.theme import (FormSpinBox, SelectionComboBox, fit_scroll_dialog, resize_for_screen,
                               set_dialog_spacing, style_button, style_dialog_buttons, style_form_fields,
                               style_heading, style_run_table, style_text)


CHART_HELP = {
    'scatter': 'Each point uses paired values from a row or the selected calculation by X.',
    'line': 'The line connects observations in the chosen X order, including repeated X values.',
    'bar': 'Each simulation has its own category positions. None draws one bar per usable row.',
    'histogram': 'Bins are shared across runs. Heights are row counts.',
    'box': 'Each run has its own distribution. Whiskers extend to observations within 1.5 × IQR.',
}


def _label(text):
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


def _literal(combo):
    index = combo.currentIndex()
    text = combo.currentText()
    return combo.itemData(index) if index >= 0 and text == combo.itemText(index) else text


def _display(value):
    return value.replace('\n', ' ⏎ ').replace('\r', ' ⏎ ').replace('\t', ' ⇥ ')


class CustomPlotBuilder(QDialog):
    def __init__(self, contract, active_runs, save, parent=None, *, existing=None):
        super().__init__(parent)
        self.active_runs = active_runs
        self.save = save
        self.existing = existing
        self.definition = None
        self.sources = discover_reports(active_runs.visible_runs)
        self.columns = ()
        self.setWindowTitle('Edit Custom Plot' if existing else 'Create Custom Plot')
        layout = QVBoxLayout(self)
        set_dialog_spacing(layout)
        title = QLabel(self.windowTitle(), self)
        style_heading(title, prominent=True)
        layout.addWidget(title)
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget(self.scroll)
        body = QVBoxLayout(content)
        body.setContentsMargins(0, 0, 8, 0)
        intro = _label('Custom plots use the CSV rows you select. You are responsible for interpreting the result.')
        style_text(intro, 'muted')
        body.addWidget(intro)
        if not self.sources:
            body.addWidget(_label('Load a visible simulation to browse and preview reports, or enter an exact relative CSV path and column names.'))
        if existing and existing.legacy_raw:
            body.addWidget(_label('This earlier definition needs review. Saving applies your chosen CSV fields and options.'))

        self.name = QLineEdit(existing.name if existing else '', content)
        self.name.setMaxLength(80)
        self.title = QLineEdit(existing.title if existing else '', content)
        self.title.setMaxLength(100)
        self.title.setPlaceholderText('Use the plot name')
        self.x_label = QLineEdit(existing.x_label if existing else '', content)
        self.y_label = QLineEdit(existing.y_label if existing else '', content)
        for label in (self.x_label, self.y_label):
            label.setMaxLength(100)
            label.setPlaceholderText('Use the default label')
        self.report, self.x, self.y = (SelectionComboBox(content) for _ in range(3))
        for combo in (self.report, self.x, self.y):
            combo.setEditable(True)
            combo.setInsertPolicy(SelectionComboBox.InsertPolicy.NoInsert)
            combo.setSizeAdjustPolicy(SelectionComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(12)
        self.report.lineEdit().setPlaceholderText('e.g. links.csv')
        for combo in (self.x, self.y):
            combo.lineEdit().setPlaceholderText('Exact CSV header')
        self.chart = self._choice(content, CHARTS, existing.chart if existing else 'scatter')
        self.aggregation = self._choice(content, AGGREGATIONS, existing.aggregation if existing else 'none')
        self.order = self._choice(content, ORDERS, existing.order if existing else 'original')
        self.period_mode = self._choice(content, PERIODS, existing.period_mode if existing else 'all')
        self.x_scale = self._choice(content, SCALES, existing.x_scale if existing else 'linear')
        self.y_scale = self._choice(content, SCALES, existing.y_scale if existing else 'linear')
        self.bins = FormSpinBox(content)
        self.bins.setRange(2, 100)
        self.bins.setValue(existing.bins if existing and existing.bins else 20)
        self.period = QLineEdit(str(existing.period) if existing and existing.period is not None else '0', content)
        self.preview = QPushButton('Preview Rows…', content)
        style_button(self.preview, compact=True)
        self.preview.clicked.connect(self._preview)
        style_form_fields(self.name, self.title, self.x_label, self.y_label, self.report, self.x, self.y,
                          self.chart, self.aggregation, self.order, self.period_mode, self.x_scale,
                          self.y_scale, self.bins, self.period)
        source_row = QHBoxLayout()
        source_row.setSpacing(6)
        source_row.addWidget(self.report, 1)
        source_row.addWidget(self.preview)
        self.help = _label('')
        style_text(self.help, 'muted')
        self.form = QFormLayout()
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.form.setVerticalSpacing(5)
        sections = {source_row: 'CSV source', self.chart: 'Chart settings', self.x_scale: 'Presentation'}
        for title, field in (
            ('&Name', self.name), ('&Report', source_row), ('Report &period', self.period_mode),
            ('Period &value', self.period), ('&Chart type', self.chart),
            ('&Aggregation', self.aggregation), ('&X field', self.x), ('&Y field', self.y),
            ('&Order', self.order), ('&Bins', self.bins), ('', self.help),
            ('X &scale', self.x_scale), ('Y s&cale', self.y_scale),
            ('&Title', self.title), ('X-axis &label', self.x_label), ('Y-axis l&abel', self.y_label),
        ):
            section = sections.get(field)
            if section:
                heading = QLabel(section, content)
                heading.setContentsMargins(0, 8, 0, 1)
                style_heading(heading)
                style_text(heading, 'info')
                self.form.addRow(heading)
            if field is self.help:
                self.form.addRow(self.help)
            else:
                self.form.addRow(title, field)
        self.form.labelForField(source_row).setBuddy(self.report)
        order = (self.name, self.report, self.preview, self.period_mode, self.period, self.chart,
                 self.aggregation, self.x, self.y, self.order, self.bins, self.x_scale, self.y_scale,
                 self.title, self.x_label, self.y_label)
        for first, second in zip(order, order[1:]):
            QWidget.setTabOrder(first, second)
        body.addLayout(self.form)
        self.error = _label('')
        style_text(self.error, 'error')
        self.error.hide()
        body.addWidget(self.error)
        body.addStretch()
        self.scroll.setWidget(content)
        layout.addWidget(self.scroll, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, self)
        self.save_button = buttons.addButton('Save and Open', QDialogButtonBox.ButtonRole.AcceptRole)
        style_dialog_buttons(buttons, self.save_button)
        self.save_button.clicked.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        report, x, y = (existing.report, existing.x, existing.y) if existing else (None, None, None)
        if existing and existing.legacy_raw:
            report, x, y = repair_suggestions(existing, contract)
        self._fill_literals(self.report, tuple(self.sources), report)
        self._load_columns(x, y)
        self.report.activated.connect(lambda _index: self._load_columns())
        self.report.lineEdit().editingFinished.connect(self._report_edited)
        for combo in (self.chart, self.aggregation, self.period_mode):
            combo.currentIndexChanged.connect(self._update_controls)
        self.name.setFocus()
        fit_scroll_dialog(self, self.scroll, 590)

    @staticmethod
    def _choice(parent, options, selected):
        combo = SelectionComboBox(parent)
        for key, text in options.items():
            combo.addItem(text, key)
        combo.setCurrentIndex(combo.findData(selected))
        return combo

    @staticmethod
    def _fill_literals(combo, choices, previous):
        with QSignalBlocker(combo):
            combo.clear()
            for value in choices:
                combo.addItem(_display(value), value)
            combo.setCurrentIndex(combo.findData(previous))
            if combo.currentIndex() < 0:
                combo.setEditText(previous or '')

    def _report_edited(self):
        if _literal(self.report) != self._last_report:
            self._load_columns()

    def _load_columns(self, x=None, y=None):
        report = _literal(self.report)
        self._last_report = report
        columns = {}
        for run in self.sources.get(report, ()):
            try:
                header, _ = preview_report(run, report, limit=0)
            except (OSError, ValueError):
                continue
            columns.update(dict.fromkeys(header))
        self.columns = tuple(columns)
        for combo, previous in ((self.x, x), (self.y, y)):
            self._fill_literals(combo, self.columns, previous)
        self._update_controls()

    def _update_controls(self):
        chart, aggregation = self.chart.currentData(), self.aggregation.currentData()
        xy = chart in XY_CHARTS
        periods = ('report_period' in self.columns or not self.columns or self.period_mode.currentData() != 'all')
        for widget, visible in (
            (self.x, chart != 'box'), (self.y, chart != 'histogram' and (not xy or aggregation != 'count')),
            (self.x_scale, chart not in ('bar', 'box')), (self.aggregation, xy), (self.order, xy),
            (self.bins, chart == 'histogram'), (self.period_mode, periods),
            (self.period, periods and self.period_mode.currentData() == 'specific'),
        ):
            self.form.setRowVisible(widget, visible)
        self.preview.setEnabled(bool(self.sources.get(_literal(self.report))))
        self.help.setText(CHART_HELP[chart])
        self.error.hide()

    def _preview(self):
        self._report_edited()
        report = _literal(self.report)
        runs = self.sources.get(report, ())
        if not runs:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle('CSV Preview')
        layout = QVBoxLayout(dialog)
        controls = QHBoxLayout()
        names = SelectionComboBox(dialog)
        style_form_fields(names)
        for run in runs:
            names.addItem(f'{self.active_runs.appearance(run).display_name} · {run.run_id}')
        names.setAccessibleName('Preview simulation')
        controls.addWidget(QLabel('Simulation', dialog))
        controls.addWidget(names, 1)
        layout.addLayout(controls)
        detail = _label('')
        layout.addWidget(detail)
        table = QTableWidget(dialog)
        style_run_table(table)
        table.setAccessibleName('Source CSV rows')
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(table)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, dialog)
        style_dialog_buttons(buttons)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)

        def show_source(index):
            table.clear()
            table.setRowCount(0)
            table.setColumnCount(0)
            try:
                columns, rows = preview_report(runs[index], report)
            except (OSError, ValueError) as error:
                detail.setText(str(error))
                return
            detail.setText(f'{report} · First {len(rows)} source rows')
            table.setColumnCount(len(columns))
            table.setHorizontalHeaderLabels([_display(value) for value in columns])
            table.setRowCount(len(rows))
            for i, row in enumerate(rows):
                for j, value in enumerate(row):
                    table.setItem(i, j, QTableWidgetItem(value))

        names.currentIndexChanged.connect(show_source)
        show_source(0)
        resize_for_screen(dialog, 700, 345)
        dialog.exec()
        dialog.deleteLater()

    def _save(self):
        existing = self.existing
        chart = self.chart.currentData()
        xy = chart in XY_CHARTS
        aggregation = self.aggregation.currentData() if xy else 'none'
        period_mode = self.period_mode.currentData()
        try:
            report = _literal(self.report)
            csv_relative_path(report)
            definition = PlotDefinition(
                existing.plot_id if existing else new_plot_id(), self.name.text().strip(), self.title.text().strip(),
                chart, report, _literal(self.x) if chart != 'box' else None,
                _literal(self.y) if chart != 'histogram' and aggregation != 'count' else None,
                self.x_label.text().strip(), self.y_label.text().strip(), aggregation,
                self.order.currentData() if xy else 'original', self.bins.value() if chart == 'histogram' else None,
                period_mode, int(self.period.text()) if period_mode == 'specific' else None,
                self.x_scale.currentData() if chart not in ('bar', 'box') else 'linear', self.y_scale.currentData(),
                existing.appearance if existing else PlotAppearance(),
            )
            validate_definition(definition)
            self.save(definition)
        except ValueError as error:
            self.error.setText(str(error))
            self.error.show()
            self.scroll.ensureWidgetVisible(self.error)
            return
        self.definition = definition
        self.accept()
