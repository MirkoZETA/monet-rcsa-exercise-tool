"""Small contract-driven form for student-facing simulation parameters."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QComboBox, QFormLayout, QGroupBox, QLabel, QSpinBox, QCheckBox, QLineEdit

from monet_gui.backend_contract import BackendContract
from monet_gui.application.simulation_config import parameter_order
from monet_gui.ui.theme import SelectionComboBox


class SimulationParameterForm(QGroupBox):
    def __init__(self, contract: BackendContract, parent=None):
        super().__init__("Simulation Configuration", parent)
        self.contract = contract
        self.controls: dict[str, QComboBox | QSpinBox | QCheckBox | QLineEdit] = {}
        layout = QFormLayout(self)

        for parameter in sorted(contract.parameters, key=parameter_order):
            if parameter["type"] == "runtime_path" or not parameter.get("visible", True):
                continue

            if parameter["type"] == "choice":
                control = SelectionComboBox(self)
                for choice in parameter["choices"]:
                    control.addItem(choice["label"], choice["id"])
                control.setCurrentIndex(control.findData(parameter.get("default")))
            elif parameter["type"] == "integer":
                control = QSpinBox(self)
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
            label.setBuddy(control)
            label.setToolTip(parameter["description"])
            control.setToolTip(parameter["description"])
            control.setEnabled(parameter.get("editable", True))
            layout.addRow(label, control)
            self.controls[parameter["id"]] = control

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
