"""Small shared Qt helpers for scientific plots."""

from matplotlib.backends.backend_qtagg import NavigationToolbar2QT
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QToolButton,
    QVBoxLayout, QWidget,
)
from monet_gui.ui.theme import (resize_for_screen, set_dialog_spacing, style_button, style_dialog_buttons,
                               style_heading)


class PlotNavigationToolbar(NavigationToolbar2QT):
    toolitems = tuple(item for item in NavigationToolbar2QT.toolitems
                      if item[0] in ("Home", "Back", "Forward", "Pan", "Zoom"))

    def __init__(self, canvas, parent, *, enabled=False):
        self.navigation_enabled = enabled
        super().__init__(canvas, parent)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        for action in self.actions():
            button = self.widgetForAction(action)
            if isinstance(button, QToolButton):
                button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
                style_button(button, compact=True)
        self.setToolTip("Use Home to reset, Zoom to inspect values, or Pan to navigate.")
        self.update_visibility()

    def update_visibility(self):
        if self.navigation_enabled and self.canvas.figure.axes and not self.canvas.isHidden():
            for mode in ("home", "pan", "zoom"):
                self._actions[mode].setEnabled(True)
            self.set_history_buttons()
            self.show()
            return
        if self._actions["pan"].isChecked():
            self.pan()
        elif self._actions["zoom"].isChecked():
            self.zoom()
        for action in self._actions.values():
            action.setEnabled(False)
        self.hide()


class PlotStatus(QWidget):
    """Keep the scientific text available and show only actionable notices in the workspace."""

    changed = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self._full_text = ""
        self._presentation_details = ""
        self._data_warning = False
        self._admission_warning = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.summary_label = QLabel(self)
        self.summary_label.setTextFormat(Qt.TextFormat.PlainText)
        self.summary_label.setWordWrap(True)
        self.summary_label.setStyleSheet(
            "background: #fff8eb; color: #74511e; border-radius: 4px; padding: 4px 8px;")
        layout.addWidget(self.summary_label)
        self.hide()

    def text(self) -> str:
        return "\n".join(part for part in (self._full_text, self._presentation_details) if part)

    def setText(self, value: str, *, warning=False) -> None:
        self._full_text = value
        self._data_warning = warning
        self._update_warning()
        self.changed.emit()

    def set_admission_warning(self, message):
        if self._admission_warning != message:
            self._admission_warning = message
            self._update_warning()

    def _update_warning(self):
        message = self._admission_warning
        if self._data_warning:
            message = (message + " " if message else "") + "Some data could not be plotted."
        self.summary_label.setText(message + " See Plot Info for details." if message else "")
        self.setVisible(bool(message))

    def set_presentation_details(self, value: str) -> None:
        if value != self._presentation_details:
            self._presentation_details = value
            self.changed.emit()


class PlotInfoDialog(QDialog):
    """A modeless reader for the scientific information on the active tab."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Plot Info")
        layout = QVBoxLayout(self)
        set_dialog_spacing(layout)
        self.heading = QLabel(self)
        self.heading.setTextFormat(Qt.TextFormat.PlainText)
        self.heading.setWordWrap(True)
        style_heading(self.heading, prominent=True)
        layout.addWidget(self.heading)
        self.reader = QPlainTextEdit(self)
        self.reader.setReadOnly(True)
        self.reader.setTabChangesFocus(True)
        self.reader.setAccessibleName("Scientific plot information")
        self.reader.setStyleSheet("QPlainTextEdit { background: white; border: 1px solid #d5dee7; "
                                  "border-radius: 5px; padding: 6px; }")
        layout.addWidget(self.reader)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, parent=self)
        style_dialog_buttons(buttons)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        resize_for_screen(self, 620, 420)

    def set_content(self, title, text, *, same_plot):
        self.heading.setText(title)
        if self.reader.toPlainText() != text or not same_plot:
            scroll = self.reader.verticalScrollBar()
            position = scroll.value() if same_plot else 0
            self.reader.setPlainText(text)
            scroll.setValue(position)


def run_legend_labels(series, active_runs):
    """Retain display names while disambiguating duplicate run identities."""
    labels = []
    for item in series:
        name = active_runs.appearance(item.run).display_name
        labels.append(name if name == item.run.run_id else f"{name} · {item.run.run_id}")
    if len(set(labels)) == len(labels):
        return labels
    labels = [f"{label} [{item.run.directory.name}]"
              for label, item in zip(labels, series, strict=True)]
    if len(set(labels)) == len(labels):
        return labels
    return [f"{label} [{item.run.directory}]"
            for label, item in zip(labels, series, strict=True)]


def run_display_labels(series, active_runs):
    """Short names for presentation; retain the established collision fallback."""
    series = tuple(series)
    full = run_legend_labels(series, active_runs)
    names = [active_runs.appearance(item.run).display_name for item in series]
    labels = [name if names.count(name) == 1 else identity
              for name, identity in zip(names, full, strict=True)]
    # A user's literal name can itself match another run's fallback identity.
    return labels if len(set(labels)) == len(labels) else full


def inspection_identity(tick, identity):
    """Keep responsive keys discoverable while retaining the complete identity."""
    visible = tick.get_text().split("\n", 1)[0]
    return f"{visible}\nIdentity: {identity}" if "…" in visible and visible != identity else identity
