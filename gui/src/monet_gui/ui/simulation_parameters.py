"""Small contract-driven form for student-facing simulation parameters."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QComboBox, QFrame, QGridLayout, QLabel, QSpinBox, QCheckBox, QLineEdit

from monet_gui.backend_contract import BackendContract
from monet_gui.application.simulation_config import parameter_order
from monet_gui.ui.theme import (BORDER, RADIUS, SURFACE, FormSpinBox, SelectionComboBox, style_form_fields,
                               style_heading, style_text)


PARAMETER_SECTIONS = {
    'route_set': 'Routing',
    'k': 'Routing',
    'route_ordering': 'Routing',
    'bitrate_set': 'Spectrum assignment',
    'spectrum_allocation': 'Spectrum assignment',
}


class SimulationParameterForm(QFrame):
    def __init__(self, contract: BackendContract, parent=None):
        super().__init__(parent)
        self.setObjectName('simulationParameters')
        self.setStyleSheet(f'QFrame#simulationParameters {{ background: {SURFACE};'
                           f' border: 1px solid {BORDER}; border-radius: {RADIUS}px; }}')
        self.contract = contract
        self.controls: dict[str, QComboBox | QSpinBox | QCheckBox | QLineEdit] = {}
        layout = QGridLayout(self)
        layout.setContentsMargins(14, 11, 14, 9)
        layout.setHorizontalSpacing(16)
        layout.setVerticalSpacing(2)
        layout.setColumnStretch(1, 1)
        row = 0
        previous_section = None

        for parameter in sorted(contract.parameters, key=parameter_order):
            if parameter["type"] == "runtime_path" or not parameter.get("visible", True):
                continue

            identifier = parameter['id']
            section = ('Topology' if parameter.get('resource_ref') == 'topologies'
                       else PARAMETER_SECTIONS.get(identifier, 'Additional parameters'))
            # Add headings to contiguous fields so a new contract keeps its CLI order.
            if section != previous_section:
                heading = QLabel(section, self)
                style_heading(heading)
                style_text(heading, 'info')
                heading.setContentsMargins(0, 7 if previous_section else 0, 0, 2)
                layout.addWidget(heading, row, 0, 1, 2)
                row += 1
                previous_section = section

            if parameter["type"] == "choice":
                control = SelectionComboBox(self)
                control.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                control.setMinimumContentsLength(15)
                for choice in parameter["choices"]:
                    control.addItem(choice["label"], choice["id"])
                control.setCurrentIndex(control.findData(parameter.get("default")))
            elif parameter["type"] == "integer":
                control = FormSpinBox(self)
                # QSpinBox stores signed 32-bit values; do not silently truncate
                # a contract default or bound that this widget cannot represent.
                minimum = parameter.get("minimum", -2**31)
                maximum = parameter.get("maximum", 2**31 - 1)
                if any(not -2**31 <= value <= 2**31 - 1
                       for value in (minimum, maximum, parameter.get("default",minimum))):
                    raise ValueError(f"Parameter {parameter['id']!r} exceeds QSpinBox's integer range.")
                control.setRange(minimum, maximum)
                control.setValue(parameter.get("default",minimum))
                if "default" not in parameter: control.clear()
            elif parameter['type']=='boolean':
                control=QCheckBox(self)
                if 'default' in parameter: control.setChecked(parameter['default'])
                else:
                    control.setTristate(True);control.setCheckState(Qt.CheckState.PartiallyChecked)
            elif parameter['type']=='string':
                control=QLineEdit(self);control.setMaxLength(parameter.get('max_length',65536));control.setText(parameter.get('default',''))
            else:
                raise ValueError(f"Unsupported parameter type {parameter['type']!r}.")

            label = QLabel(parameter["label"], self)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            label.setMinimumWidth(min(label.fontMetrics().horizontalAdvance(label.text()) + 2, 160))
            label.setMaximumWidth(160)
            label.setBuddy(control)
            label.setToolTip(parameter["description"])
            control.setToolTip(parameter["description"])
            control.setAccessibleDescription(parameter["description"])
            control.setEnabled(parameter.get("editable", True))
            layout.addWidget(label, row, 0)
            style_form_fields(control)
            if isinstance(control, (QSpinBox, QCheckBox)):
                layout.addWidget(control, row, 1, Qt.AlignmentFlag.AlignLeft)
            else:
                layout.addWidget(control, row, 1)
            row += 1
            if description := parameter['description']:
                help_text = QLabel(description, self)
                help_text.setTextFormat(Qt.TextFormat.PlainText)
                help_text.setWordWrap(True)
                help_text.setContentsMargins(0, 0, 0, 1)
                style_text(help_text, 'muted')
                layout.addWidget(help_text, row, 1)
                row += 1
            self.controls[identifier] = control

    def selections(self) -> dict[str, object]:
        """Return GUI-facing values, with defaults for hidden/locked parameters.

        Runtime paths are excluded. Even programmatic changes to disabled
        controls cannot override a contract's non-editable default here.
        """
        selections = self.contract.defaults
        for parameter in self.contract.parameters:
            identifier = parameter["id"]
            if identifier not in self.controls or not parameter.get("editable", True):
                continue
            control = self.controls[identifier]
            if isinstance(control, QComboBox):
                if control.currentData() is None:
                    if not parameter.get('required',True): continue
                    raise ValueError(f'Choose {parameter["label"]}.')
                selections[identifier] = control.currentData()
            elif isinstance(control,QCheckBox):
                if control.checkState()==Qt.CheckState.PartiallyChecked:
                    if not parameter.get('required',True): continue
                    raise ValueError('Choose a boolean value.')
                selections[identifier]=control.isChecked()
            elif isinstance(control,QLineEdit):
                if not control.text() and not parameter.get('required',True) and 'default' not in parameter: continue
                selections[identifier]=control.text()
            else:
                if not control.text():
                    if not parameter.get('required',True): continue
                    raise ValueError(f'Enter {parameter["label"]}.')
                control.interpretText()
                selections[identifier] = control.value()
        return selections
