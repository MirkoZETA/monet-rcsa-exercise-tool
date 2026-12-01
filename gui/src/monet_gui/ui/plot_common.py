"""Small shared Qt helpers for scientific plots."""

import re

from matplotlib.backends.backend_qtagg import NavigationToolbar2QT
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPlainTextEdit, QToolButton, QVBoxLayout, QWidget


class PlotNavigationToolbar(NavigationToolbar2QT):
    toolitems = tuple(item for item in NavigationToolbar2QT.toolitems
                      if item[0] in ("Home", "Back", "Forward", "Pan", "Zoom"))

    def __init__(self, canvas, parent):
        super().__init__(canvas, parent)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.setStyleSheet("""
            QToolButton { color: #263b50; background: #ffffff; border: 1px solid #b9c7d2;
                          border-radius: 4px; padding: 3px 7px; }
            QToolButton:checked { background: #dcebf5; }
            QToolButton:disabled { color: #9aa9b6; }
        """)
        self.setToolTip("Use Home to reset, Zoom to inspect values, or Pan to navigate.")
        self.update_visibility()

    def update_visibility(self):
        """Keep scientific navigation unavailable without removing its machinery."""
        if self._actions["pan"].isChecked():
            self.pan()
        elif self._actions["zoom"].isChecked():
            self.zoom()
        for action in self._actions.values():
            action.setEnabled(False)
        self.hide()


class PlotStatus(QWidget):
    """Compact status with the unabridged scientific text one click away.

    The text()/setText() methods retain the panels' existing status interface.
    Expanding details never changes the underlying plot or navigation history.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._full_text = ""
        self._presentation_details = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        self.summary_label = QLabel(self)
        self.summary_label.setTextFormat(Qt.TextFormat.PlainText)
        self.summary_label.setWordWrap(True)
        self.summary_label.setStyleSheet("color: #40566a; padding: 2px 0;")
        self.details_button = QToolButton(self)
        self.details_button.setText("Details ▸")
        self.details_button.setCheckable(True)
        self.details_button.setAccessibleName("Show scientific details")
        self.details_button.setToolTip("Show the complete scientific definition, counts, and exclusions")
        self.details_button.setStyleSheet("QToolButton { color: #1d527b; border: 0; padding: 2px 5px; }")
        self.details_button.toggled.connect(self._toggle_details)
        header.addWidget(self.summary_label, 1)
        header.addWidget(self.details_button)
        layout.addLayout(header)
        self.details_text = QPlainTextEdit(self)
        self.details_text.setReadOnly(True)
        self.details_text.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.details_text.setMaximumHeight(112)
        self.details_text.setStyleSheet("QPlainTextEdit { color: #40566a; background: #f8fafc; "
                                        "border: 1px solid #dce4eb; border-radius: 3px; }")
        self.details_text.hide()
        layout.addWidget(self.details_text)
        self.hide()

    def text(self) -> str:
        return "\n".join(part for part in (self._full_text, self._presentation_details) if part)

    def setText(self, value: str) -> None:
        self._full_text = value
        self.details_text.setPlainText(self.text())
        if not value:
            self.hide()
            return
        self.summary_label.setText(self._summary(value))
        self.show()

    def set_presentation_details(self, value: str) -> None:
        """Keep optional display-key mappings separate from scientific status."""
        if value != self._presentation_details:
            self._presentation_details = value
            self.details_text.setPlainText(self.text())

    @staticmethod
    def _summary(value: str) -> str:
        first = re.split(r"(?<=[.!?])\s+", value, maxsplit=1)[0]
        if len(first) > 145:
            first = first[:142].rsplit(" ", 1)[0] + "…"
        counts = re.findall(r"\bn\s*=\s*\d+", value)
        if not counts:
            counts = re.findall(r"\btotal\s+(?:counted\s*=\s*)?\d+", value)
        if counts and not any(count in first for count in counts):
            first += " · " + ", ".join(counts[:3])
            if len(counts) > 3:
                first += "…"
        warning = re.search(
            r"(?i)(excluded runs?:|omitted(?: runs)?:|invalid rows?:|missing report|"
            r"\b[1-9][0-9]*\s+(?:missing|invalid|rejected|omitted|out of range)\b)", value)
        if warning and "review details" not in first.lower():
            first += " · review details"
        return first

    def _toggle_details(self, checked: bool) -> None:
        self.details_text.setVisible(checked)
        self.details_button.setText("Details ▾" if checked else "Details ▸")
        self.details_button.setAccessibleName("Hide scientific details" if checked
                                              else "Show scientific details")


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
