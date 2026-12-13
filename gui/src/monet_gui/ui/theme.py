"""Shared widget behavior and application-wide light appearance."""

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPalette, QPen, QPixmap
from PyQt6.QtWidgets import QApplication, QComboBox, QStyle


def available_client_size(window):
    """Leave room in the screen's logical work area for window decorations."""
    screen = window.screen()
    if screen is None:
        return window.maximumSize()
    title_height = (0 if window.windowFlags() & Qt.WindowType.FramelessWindowHint
                    else window.style().pixelMetric(QStyle.PixelMetric.PM_TitleBarHeight))
    return (screen.availableGeometry().size() - QSize(12, title_height + 12)).expandedTo(QSize(1, 1))


def resize_for_screen(window, width, height):
    window.resize(QSize(width, height).boundedTo(available_client_size(window)))


def information_icon():
    """Draw the Network information mark without relying on a font glyph."""
    icon = QIcon()
    color = QColor("#285f88")
    for scale in (1, 2, 3):
        image = QPixmap(18 * scale, 18 * scale)
        image.setDevicePixelRatio(scale)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(color, 1.4, cap=Qt.PenCapStyle.RoundCap))
        painter.drawEllipse(QRectF(2, 2, 14, 14))
        painter.drawLine(QPointF(9, 8.5), QPointF(9, 12.5))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(QPointF(9, 5.9), 0.9, 0.9)
        painter.end()
        icon.addPixmap(image)
    return icon


class SelectionComboBox(QComboBox):
    """Open on a completed click so the popup receives only later clicks."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._opening_click = False

    def mousePressEvent(self, event):
        if (event.button() == Qt.MouseButton.LeftButton
                and not self.isEditable() and not self.view().isVisible()
                and self.rect().contains(event.position().toPoint())):
            self._opening_click = True
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or not self._opening_click:
            super().mouseReleaseEvent(event)
            return
        self._opening_click = False
        event.accept()
        if self.rect().contains(event.position().toPoint()):
            # Bypass Qt's press-to-open timer. The popup handles selection,
            # dismissal, and activation signals through the standard widget.
            self.showPopup()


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
