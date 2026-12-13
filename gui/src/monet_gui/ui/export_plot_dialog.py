"""Compact export workflow; rendering stays in the existing save_plot service."""
import os
from pathlib import Path

from PyQt6.QtCore import QSettings, QStandardPaths, Qt, pyqtSignal
from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog,
                             QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                             QPushButton, QVBoxLayout)
from monet_gui.ui.plot_export import FORMATS, ExportDestinationExists, save_plot
from monet_gui.ui.theme import SelectionComboBox, resize_for_screen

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
        form = QFormLayout()
        self.plot_label = QLabel(title, self)
        self.plot_label.setTextFormat(Qt.TextFormat.PlainText)
        self.plot_label.setWordWrap(True)
        form.addRow('Plot', self.plot_label)
        self.format_combo = SelectionComboBox(self)
        self.format_combo.addItems([f.upper() for f in FORMATS])
        form.addRow('Format', self.format_combo)
        self.dpi_combo = SelectionComboBox(self)
        for dpi in (150, 300, 600):self.dpi_combo.addItem(f'{dpi} DPI', dpi)
        self.dpi_combo.setCurrentIndex(1)
        form.addRow('Resolution', self.dpi_combo)
        self.size_combo = SelectionComboBox(self)
        for title, size in (('Compact — 8 × 5 inches', (8, 5)),
                            ('Standard — 10 × 6 inches', (10, 6)),
                            ('Large — 12 × 7 inches', (12, 7))):
            self.size_combo.addItem(title, size)
        self.size_combo.setCurrentIndex(1)
        form.addRow('Figure Size', self.size_combo)
        self.filename_edit = QLineEdit(plot_id+'.svg', self)
        form.addRow('Filename', self.filename_edit)
        default = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or str(Path.home())
        self.directory_edit = QLineEdit(str(self.settings.value('export/directory', default)), self)
        directory_row = QHBoxLayout()
        directory_row.addWidget(self.directory_edit)
        self.browse_button = QPushButton('Browse', self)
        directory_row.addWidget(self.browse_button)
        form.addRow('Location', directory_row)
        layout.addLayout(form)
        self.error_label = QLabel(self)
        self.error_label.setTextFormat(Qt.TextFormat.PlainText)
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet('color: #a12c27;')
        layout.addWidget(self.error_label)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, self)
        self.export_button = self.buttons.addButton('Export', QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.rejected.connect(self.reject)
        self.export_button.clicked.connect(self._export)
        layout.addWidget(self.buttons)
        self.browse_button.clicked.connect(self._browse)
        self.format_combo.currentIndexChanged.connect(self._format_changed)
        self._format_changed()
        resize_for_screen(self, 540, 330)

    def _format_changed(self):
        fmt = self.format_combo.currentText().lower()
        self.dpi_combo.setEnabled(fmt == 'png')
        name = self.filename_edit.text()
        if name and '/' not in name and '\\' not in name and name not in ('.', '..'):
            self.filename_edit.setText(str(Path(name).with_suffix('.'+fmt)))

    def _browse(self):
        directory = QFileDialog.getExistingDirectory(self, 'Export location', self.directory_edit.text())
        if directory:self.directory_edit.setText(directory)

    def _export(self):
        figure = None
        warnings = []
        self.error_label.clear()
        try:
            name = validate_filename(self.filename_edit.text())
            fmt = self.format_combo.currentText().lower()
            filename = Path(name).with_suffix('.'+fmt)
            validate_filename(filename.name)
            directory = Path(self.directory_edit.text()).expanduser()
            if not directory.is_absolute() or not directory.is_dir():
                raise ValueError('Choose an existing absolute destination directory.')
            state = self.still_current()
            if not state:
                raise ValueError('The selected plot changed, is unavailable or is updating. Retry when current, or reopen Export.')
            def validate_current():
                if self.still_current() != state:
                    raise ValueError('The selected plot changed or is updating. Retry when current, or reopen Export.')
            size = self.size_combo.currentData()
            if size not in ((8, 5), (10, 6), (12, 7)):
                raise ValueError('Choose a valid Figure Size.')
            dpi = self.dpi_combo.currentData() if fmt == 'png' else 300
            if fmt not in FORMATS or dpi not in (150, 300, 600):
                raise ValueError('Choose a valid export format and resolution.')
            figure = self.create_figure(size)
            validate_current()
            index = 0
            while True:
                candidate = directory / (filename.name if index == 0 else _collision_filename(filename, index))
                validate_filename(candidate.name)
                if not os.path.lexists(candidate):
                    try:
                        warning = save_plot(figure, candidate, fmt, dpi=dpi,
                                            before_publish=validate_current)
                        if warning:
                            warnings.append(warning)
                        break
                    except ExportDestinationExists as collision:
                        warnings.extend(getattr(collision, '__notes__', ()))
                index += 1
        except Exception as error:
            self.error_label.setText('\n'.join((str(error), *getattr(error, '__notes__', ()), *warnings)))
            return
        else:
            self.settings.setValue('export/directory', str(directory))
            self.exported.emit(str(candidate))
            self.accept()
        finally:
            if figure is not None:
                figure.clear()
        if warnings:
            notice = QMessageBox(QMessageBox.Icon.Warning, 'Export completed',
                                 f'Exported {candidate}\n\n' + '\n'.join(warnings),
                                 QMessageBox.StandardButton.Ok, self.parentWidget())
            notice.setTextFormat(Qt.TextFormat.PlainText)
            notice.exec()
            notice.deleteLater()
