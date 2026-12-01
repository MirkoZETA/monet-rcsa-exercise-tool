"""Application-wide light appearance, independent of the desktop color scheme."""

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication


def apply_light_theme(app: QApplication) -> None:
    """Use Qt's cross-platform widgets and explicit active/inactive/disabled colors."""
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    app.setStyle("Fusion")
    palette = QPalette()
    colors = {
        "Window": "#f5f6f8", "WindowText": "#202830",
        "Base": "#ffffff", "AlternateBase": "#f0f3f6", "Text": "#202830",
        "Button": "#e9edf2", "ButtonText": "#202830",
        "Light": "#ffffff", "Midlight": "#eef1f5", "Mid": "#b6bec8",
        "Dark": "#788390", "Shadow": "#4b5563", "BrightText": "#ffffff",
        "Highlight": "#2463a6", "HighlightedText": "#ffffff", "Accent": "#2463a6",
        "ToolTipBase": "#fffde7", "ToolTipText": "#202830",
        "Link": "#175da8", "LinkVisited": "#70469b", "PlaceholderText": "#68717d",
    }
    for role, color in colors.items():
        palette.setColor(getattr(QPalette.ColorRole, role), QColor(color))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text,
                 QPalette.ColorRole.ButtonText, QPalette.ColorRole.PlaceholderText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor("#606a76"))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Button, QColor("#f1f3f5"))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Highlight, QColor("#dce3ec"))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.HighlightedText, QColor("#68717d"))
    app.setPalette(palette)
