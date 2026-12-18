"""Shared export controls and publication for plots and Network."""
from contextlib import contextmanager
from functools import partial
import os
from pathlib import Path

from PyQt6.QtCore import QSettings, QSignalBlocker, QStandardPaths, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
    QLabel, QLayout, QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
)
from monet_gui.ui.plot_export import EXPORT_DPI, EXPORT_SIZES, FORMATS, ExportDestinationExists, save_export, save_plot
from monet_gui.ui.theme import (SelectionComboBox, resize_for_screen, set_dialog_spacing, style_button,
                               style_dialog_buttons, style_form_fields, style_heading, style_text)

MAX_FILENAME_BYTES = 255


def validate_filename(name):
    if (not name or name.strip() != name or name in ('.', '..')
            or name.endswith(('.', ' ')) or any(c in '<>:"/\\|?*' or ord(c) < 32 for c in name)
            or len(name.encode('utf-8')) > MAX_FILENAME_BYTES):
        raise ValueError('Enter a filename without path separators, reserved characters or trailing spaces/dots.')
    # Portable exports should remain usable when copied to Windows.
    if name.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}:
        raise ValueError('Choose a filename that is not a reserved device name.')
    return name


def _collision_filename(filename, index):
    ending = f'_{index}{filename.suffix}'
    stem_budget = MAX_FILENAME_BYTES - len(ending.encode('utf-8'))
    # The validated stem is UTF-8. A byte cut can leave one partial trailing character.
    stem = filename.stem.encode('utf-8')[:stem_budget].decode('utf-8', errors='ignore')
    return stem + ending


class ExportPlotDialog(QDialog):
    exported = pyqtSignal(str)

    def __init__(self, create_figure, title, plot_id, parent=None, *, still_current=lambda: True, settings=None):
        super().__init__(parent)
        self.setWindowTitle('Export')
        self.create_figure = create_figure
        self.still_current = still_current
        self.settings = settings if settings is not None else QSettings('MONet', 'MONet GUI')
        layout = QVBoxLayout(self)
        set_dialog_spacing(layout)
        self.form = form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setVerticalSpacing(8)
        self.plot_label = QLabel(title, self)
        self.plot_label.setTextFormat(Qt.TextFormat.PlainText)
        self.plot_label.setWordWrap(True)
        style_heading(self.plot_label, prominent=True)
        layout.addWidget(self.plot_label)
        self.format_combo = SelectionComboBox(self)
        self.format_combo.addItems([f.upper() for f in FORMATS])
        form.addRow('Format', self.format_combo)
        self.dpi_combo = SelectionComboBox(self)
        for dpi in EXPORT_DPI:
            self.dpi_combo.addItem(f'{dpi} DPI', dpi)
        self.dpi_combo.setCurrentIndex(1)
        form.addRow('Resolution', self.dpi_combo)
        self.size_combo = SelectionComboBox(self)
        for label, (width, height) in zip(('Compact', 'Standard', 'Large'), EXPORT_SIZES, strict=True):
            self.size_combo.addItem(f'{label} — {width} × {height} inches', (width, height))
        self.size_combo.setCurrentIndex(1)
        form.addRow('Figure Size', self.size_combo)
        self.filename_edit = QLineEdit(plot_id+'.svg', self)
        form.addRow('Filename', self.filename_edit)
        default = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or str(Path.home())
        self.directory_edit = QLineEdit(str(self.settings.value('export/directory', default)), self)
        directory_row = QHBoxLayout()
        directory_row.addWidget(self.directory_edit)
        self.browse_button = QPushButton('Browse', self)
        style_button(self.browse_button, compact=True)
        style_form_fields(self.format_combo, self.dpi_combo, self.size_combo, self.filename_edit, self.directory_edit)
        directory_row.addWidget(self.browse_button)
        form.addRow('Location', directory_row)
        form.labelForField(directory_row).setBuddy(self.directory_edit)
        layout.addLayout(form)
        self.error_label = QLabel(self)
        self.error_label.setTextFormat(Qt.TextFormat.PlainText)
        self.error_label.setWordWrap(True)
        style_text(self.error_label, 'error')
        self.error_label.hide()
        self._input_error = None
        layout.addWidget(self.error_label)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, self)
        self.export_button = self.buttons.addButton('Export', QDialogButtonBox.ButtonRole.AcceptRole)
        style_dialog_buttons(self.buttons, self.export_button)
        self.buttons.rejected.connect(self.reject)
        self.export_button.clicked.connect(self._export)
        layout.addStretch()
        layout.addWidget(self.buttons)
        self.browse_button.clicked.connect(self._browse)
        self.format_combo.currentIndexChanged.connect(self._format_changed)
        self.filename_edit.textChanged.connect(lambda: self._update_input_error('filename'))
        self.directory_edit.textChanged.connect(lambda: self._update_input_error('directory'))
        self._format_changed()
        resize_for_screen(self, 540, 330)

    def _format_changed(self):
        fmt = self._format()
        self.dpi_combo.setEnabled(fmt == 'png')
        name = self.filename_edit.text()
        if fmt and name and '/' not in name and '\\' not in name and name not in ('.', '..'):
            self.filename_edit.setText(str(Path(name).with_suffix('.'+fmt)))
        self._update_input_error('filename')

    def _format(self):
        return self.format_combo.currentText().lower()

    def _filename(self):
        name = validate_filename(self.filename_edit.text())
        fmt = self._format()
        filename = Path(name).with_suffix('.' + fmt) if fmt else Path(name)
        validate_filename(filename.name)
        return filename

    def _directory(self):
        directory = Path(self.directory_edit.text()).expanduser()
        if not directory.is_absolute() or not directory.is_dir():
            raise ValueError('Choose an existing absolute destination directory.')
        return directory

    def _show_error(self, error, warnings=()):
        self.error_label.setText('\n'.join((str(error), *getattr(error, '__notes__', ()), *warnings)))
        self.error_label.show()

    def _clear_error(self):
        self.error_label.clear()
        self.error_label.hide()

    def _validate_input(self, field, read):
        try:
            return read()
        except (ValueError, OSError, RuntimeError) as error:
            self._input_error = field
            self._show_error(error)
            return None

    def _update_input_error(self, field):
        if self._input_error == field:
            read = self._filename if field == 'filename' else self._directory
            if self._validate_input(field, read) is not None:
                self._input_error = None
                self._clear_error()

    def _browse(self):
        directory = QFileDialog.getExistingDirectory(self, 'Export location', self.directory_edit.text())
        if directory:
            self.directory_edit.setText(directory)

    @contextmanager
    def _prepare_export(self, fmt):
        size = self.size_combo.currentData()
        if size not in EXPORT_SIZES:
            raise ValueError('Choose a valid Figure Size.')
        dpi = self.dpi_combo.currentData() if fmt == 'png' else 300
        if fmt not in FORMATS or dpi not in EXPORT_DPI:
            raise ValueError('Choose a valid export format and resolution.')
        figure = self.create_figure(size)
        try:
            yield partial(save_plot, figure, fmt=fmt, dpi=dpi)
        finally:
            figure.clear()

    def _export(self):
        warnings = []
        self._input_error = None
        self._clear_error()
        filename = self._validate_input('filename', self._filename)
        if filename is None:
            return
        directory = self._validate_input('directory', self._directory)
        if directory is None:
            return
        try:
            state = self.still_current()
            if not state:
                raise ValueError('The visualization changed, is unavailable or is updating. Retry when current, or reopen Export.')

            def validate_current():
                if self.still_current() != state:
                    raise ValueError('The visualization changed or is updating. Retry when current, or reopen Export.')

            with self._prepare_export(self._format()) as save:
                validate_current()
                index = 0
                while True:
                    candidate = directory / (filename.name if index == 0 else _collision_filename(filename, index))
                    validate_filename(candidate.name)
                    if not os.path.lexists(candidate):
                        try:
                            warning = save(candidate, before_publish=validate_current)
                            if warning:
                                warnings.append(warning)
                            break
                        except ExportDestinationExists as collision:
                            warnings.extend(getattr(collision, '__notes__', ()))
                    index += 1
        except Exception as error:
            self._show_error(error, warnings)
            return
        self.settings.setValue('export/directory', str(directory))
        self.exported.emit(str(candidate))
        self.accept()
        if warnings:
            notice = QMessageBox(QMessageBox.Icon.Warning, 'Export completed',
                                 f'Exported {candidate}\n\n' + '\n'.join(warnings),
                                 QMessageBox.StandardButton.Ok, self.parentWidget())
            notice.setTextFormat(Qt.TextFormat.PlainText)
            notice.exec()
            notice.deleteLater()


class ExportNetworkDialog(ExportPlotDialog):
    def __init__(self, panel, parent=None, *, still_current, settings=None):
        super().__init__(None, 'Network', 'network', parent, settings=settings)
        self.panel = panel
        self.still_current = lambda: still_current(self.current_view)
        self.form.labelForField(self.size_combo).setText('Network Size')
        self.area_combo = SelectionComboBox(self)
        self.area_combo.addItems(('Full Network', 'Current View'))
        self.form.insertRow(0, 'Export Area', self.area_combo)
        self.include_legend = QCheckBox('Include Legend', self)
        self.include_legend.setChecked(True)
        style_form_fields(self.area_combo, self.include_legend)
        self.form.insertRow(4, '', self.include_legend)
        self.setTabOrder(self.area_combo, self.format_combo)
        self.setTabOrder(self.size_combo, self.include_legend)
        self.setTabOrder(self.include_legend, self.filename_edit)
        self.area_combo.setFocus()
        self._full_format = 'SVG'
        self.area_combo.currentIndexChanged.connect(self._area_changed)
        self._format_changed()
        self.layout().setVerticalSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        resize_for_screen(self, 540, self.sizeHint().height())

    @property
    def current_view(self):
        return self.area_combo.currentText() == 'Current View'

    def _area_changed(self):
        if self.current_view:
            self._full_format = self.format_combo.currentText()
        with QSignalBlocker(self.format_combo):
            self.format_combo.clear()
            self.format_combo.addItems(('PNG',) if self.current_view else [fmt.upper() for fmt in FORMATS])
            if not self.current_view:
                self.format_combo.setCurrentText(self._full_format)
        self.format_combo.setEnabled(not self.current_view)
        self.form.setRowVisible(self.size_combo, not self.current_view)
        self.form.setRowVisible(self.include_legend, not self.current_view)
        self._format_changed()

    def _format_changed(self):
        super()._format_changed()
        self.form.setRowVisible(self.dpi_combo, hasattr(self, 'area_combo')
                                and not self.current_view and self._format() == 'png')

    @contextmanager
    def _prepare_export(self, fmt):
        from monet_gui.ui.network_export import prepare_network_export

        with prepare_network_export(
            self.panel, current_view=self.current_view, fmt=fmt, size=self.size_combo.currentData(),
            dpi=self.dpi_combo.currentData() if fmt == 'png' else 300,
            include_legend=self.include_legend.isChecked(),
        ) as write:
            yield partial(save_export, write)
