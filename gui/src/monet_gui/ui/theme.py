"""Shared Qt behavior, brand assets and opt-in widget styling."""

from pathlib import Path

from PyQt6.QtCore import QPointF, QRectF, QSettings, QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPalette, QPen, QPixmap, QPolygonF
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QLineEdit, QPushButton, QSpinBox, QStyle,
    QStyleOptionComboBox, QStyleOptionSpinBox, QStylePainter, QWidget,
)


NAVY = '#142a40'
BLUE = '#245c86'
TEAL = '#32c4b5'
BACKGROUND = '#f5f7fa'
SURFACE = '#ffffff'
BORDER = '#d5dee7'
CONTROL_BORDER = '#a0afbe'
TEXT = '#202830'
SECONDARY_TEXT = '#4d6176'
HOVER = '#eef4f9'
SELECTED = '#dfedf9'
FOCUS = '#245b84'
DISABLED_SURFACE = '#edf1f5'
DISABLED_TEXT = '#536579'
RADIUS = 5

INTERFACE_SIZE_KEY = 'interface/size_percent'
INTERFACE_SIZES = (100, 125, 150, 175, 200, 300, 400)


def interface_size(settings=None):
    if settings is None:
        settings = QSettings('MONet', 'MONet GUI')
    try:
        percent = settings.value(INTERFACE_SIZE_KEY, 100, type=int)
    except (TypeError, ValueError):
        return 100
    return percent if percent in INTERFACE_SIZES else 100


def interface_size_factor():
    """The preference applied at startup (the pending setting may differ)."""
    app = QApplication.instance()
    if app is None:
        return 1.0
    return app.property('monetInterfaceSizeFactor') or 1.0


def application_icon() -> QIcon:
    return QIcon(str(Path(__file__).with_name('monet-mark.svg')))


class BrandMark(QWidget):
    """Paint the application icon at the widget's current screen scale."""

    def __init__(self, size, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._icon = application_icon()

    def paintEvent(self, event):
        painter = QPainter(self)
        self._icon.paint(painter, self.rect())
        painter.end()


def style_heading(label, *, prominent=False):
    font = label.font()
    font.setBold(True)
    if prominent and font.pointSizeF() > 0:
        font.setPointSizeF(font.pointSizeF() * 1.35)
    label.setFont(font)


def style_button(button, role='secondary', *, compact=False):
    """Style one Qt action without changing its role, icon or activation rules."""
    fill, text, edge, hover, down, default, focus = {
        'primary': (BLUE, SURFACE, BLUE, '#20537a', '#173b57', '#38749c', '#9ad9ff'),
        'secondary': (SURFACE, NAVY, BORDER, HOVER, '#d4e4f2', '#8faac0', FOCUS),
        'destructive': ('#fff6f5', '#972e2b', '#e3b6b3', '#fbe8e6', '#f4d0cd', '#bd7772', FOCUS),
    }[role]
    kind = 'QPushButton' if isinstance(button, QPushButton) else 'QToolButton'
    padding = '3px 7px' if compact else '4px 11px'
    button.setStyleSheet(f"""
        {kind} {{ background: {fill}; color: {text}; border: 2px solid {edge};
            border-radius: {RADIUS}px; padding: {padding}; font-weight: 600; }}
        {kind}:default {{ border-color: {default}; }}
        {kind}:hover:enabled {{ background: {hover}; }}
        {kind}:checked {{ background: {SELECTED}; border-color: #83a7c3; color: {NAVY}; }}
        {kind}:pressed:enabled {{ background: {down}; border-color: {down}; }}
        {kind}:focus {{ border-color: {focus}; }}
        {kind}:disabled {{ background: {DISABLED_SURFACE}; border-color: {BORDER}; color: {DISABLED_TEXT}; }}
    """)


def style_dialog_buttons(box, primary=None):
    """Keep the platform's dialog order and roles with text-only action labels."""
    for button in box.buttons():
        button.setIcon(QIcon())
        style_button(button, 'primary' if button is primary else 'secondary')


def style_form_fields(*widgets):
    """Opt-in single-line controls. Keep the Qt indicators and popup behavior."""
    for widget in widgets:
        if isinstance(widget, SelectionComboBox):
            widget.setProperty('flatIndicator', True)
            kind, padding = 'QComboBox', '3px 21px 3px 7px'
            controls = f"""
                QComboBox::drop-down {{ subcontrol-origin: border; width: 21px; border: 0; }}
                QComboBox QLineEdit {{ background: transparent; border: 0; padding: 0; color: {TEXT}; }}
                QComboBox QLineEdit:disabled {{ color: {DISABLED_TEXT}; }}
            """
        elif isinstance(widget, FormSpinBox):
            kind, padding = 'QSpinBox', '3px 20px 3px 0'
            widget.lineEdit().setTextMargins(6, 0, 0, 0)
            controls = f"""
                QSpinBox QLineEdit {{ background: transparent; border: 0; padding: 0; }}
                QSpinBox::up-button, QSpinBox::down-button {{ subcontrol-origin: border;
                    width: 20px; border: 0; }}
                QSpinBox::up-button:hover:enabled, QSpinBox::down-button:hover:enabled {{ background: {HOVER}; }}
                QSpinBox::up-button:pressed, QSpinBox::down-button:pressed {{ background: {SELECTED}; }}
            """
        elif isinstance(widget, QLineEdit):
            kind, padding, controls = 'QLineEdit', '3px 7px', ''
        elif isinstance(widget, QCheckBox):
            widget.setStyleSheet(f"""
                QCheckBox {{ color: {TEXT}; spacing: 7px; padding: 2px 3px;
                    border: 1px solid transparent; border-radius: {RADIUS}px; }}
                QCheckBox:hover:enabled {{ background: {HOVER}; }}
                QCheckBox:focus {{ border-color: {FOCUS}; }}
                QCheckBox:disabled {{ color: {DISABLED_TEXT}; }}
            """)
            continue
        else:
            continue
        widget.setStyleSheet(f"""
            {kind} {{ background: {SURFACE}; color: {TEXT}; border: 1px solid {CONTROL_BORDER};
                border-radius: {RADIUS}px; padding: {padding}; min-height: 18px;
                selection-background-color: {BLUE}; selection-color: {SURFACE}; }}
            {kind}:hover:enabled {{ border-color: #748da3; }}
            {kind}:focus, {kind}:on {{ border-color: {FOCUS}; background: #f7fbff; }}
            {kind}:disabled {{ background: {DISABLED_SURFACE}; border-color: {BORDER}; color: {DISABLED_TEXT}; }}
            {controls}
        """)


def style_text(label, tone):
    color = {'muted': SECONDARY_TEXT, 'info': BLUE, 'success': '#14634f',
             'warning': '#775015', 'error': '#972e2b'}[tone]
    palette = label.palette()
    palette.setColor(QPalette.ColorRole.WindowText, QColor(color))
    label.setPalette(palette)


def set_dialog_spacing(layout):
    layout.setContentsMargins(16, 14, 16, 14)
    layout.setSpacing(10)


def style_run_table(table):
    table.setAlternatingRowColors(True)
    table.verticalHeader().setDefaultSectionSize(table.fontMetrics().height() + 8)
    table.setStyleSheet(f'QTableWidget {{ border: 1px solid {BORDER}; gridline-color: {BORDER}; }}')
    style_table_header(table.horizontalHeader())


def style_table_header(header):
    header.setStyleSheet(f"""
        QHeaderView::section {{ background: {HOVER}; color: {NAVY}; font-weight: 600;
            border: 0; border-right: 1px solid {BORDER}; border-bottom: 1px solid {BORDER}; padding: 3px 5px; }}
    """)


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


def fit_scroll_dialog(dialog, scroll, preferred_width):
    """Size the initial window to visible form rows and the fixed action area."""
    dialog.ensurePolished()
    width = min(preferred_width, available_client_size(dialog).width())
    layout = dialog.layout()
    margins = layout.contentsMargins()
    frame = 2 * scroll.frameWidth()
    content_width = width - margins.left() - margins.right() - frame
    content = scroll.widget().layout()
    content_height = max(content.totalHeightForWidth(content_width), content.totalMinimumSize().height())
    if not content.hasHeightForWidth():
        content_height = content.totalSizeHint().height()
    outer_height = max(layout.totalHeightForWidth(width), layout.totalSizeHint().height())
    chrome = outer_height - scroll.sizeHint().height()
    resize_for_screen(dialog, width, content_height + frame + chrome)


def workspace_icon(name):
    """Draw small action marks using the same stroke and logical icon bounds."""
    paths = {
        'close': (((5, 5), (11, 11)), ((11, 5), (5, 11))),
        'add': (((3.5, 8), (12.5, 8)), ((8, 3.5), (8, 12.5))),
        'style': (((3, 5), (13, 5)), ((10, 3), (10, 7)),
                  ((3, 11), (13, 11)), ((6, 9), (6, 13))),
        'export': (((8, 2.5), (8, 9.5)), ((5.5, 7), (8, 9.5), (10.5, 7)),
                   ((3, 10), (3, 13), (13, 13), (13, 10))),
        'expand': (((4, 10), (8, 6), (12, 10)),),
        'collapse': (((4, 6), (8, 10), (12, 6)),),
    }
    icon = QIcon()
    for scale in (1, 2, 3, 4):
        for mode, color in ((QIcon.Mode.Normal, SECONDARY_TEXT), (QIcon.Mode.Disabled, DISABLED_TEXT)):
            image = QPixmap(16 * scale, 16 * scale)
            image.setDevicePixelRatio(scale)
            image.fill(Qt.GlobalColor.transparent)
            painter = QPainter(image)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor(color), 1.5, cap=Qt.PenCapStyle.RoundCap,
                                join=Qt.PenJoinStyle.RoundJoin))
            for path in paths[name]:
                painter.drawPolyline(QPolygonF([QPointF(x, y) for x, y in path]))
            painter.end()
            icon.addPixmap(image, mode)
    return icon


def information_icon():
    """Draw the Network information mark without relying on a font glyph."""
    icon = QIcon()
    color = QColor("#285f88")
    for scale in (1, 2, 3, 4):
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

    def paintEvent(self, event):
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        if self.property('elideSelection') and not self.isEditable():
            field = self.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, option,
                                               QStyle.SubControl.SC_ComboBoxEditField, self)
            icon_width = 0 if option.currentIcon.isNull() else option.iconSize.width() + 4
            option.currentText = option.fontMetrics.elidedText(
                option.currentText, Qt.TextElideMode.ElideRight, max(0, field.width() - icon_width))
            painter = QStylePainter(self)
            painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
            painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)
            painter.end()
        else:
            super().paintEvent(event)
        if self.property('flatIndicator'):
            area = self.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, option,
                                               QStyle.SubControl.SC_ComboBoxArrow, self)
            _draw_chevrons(self, ((area, False, self.isEnabled()),))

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


class FormSpinBox(QSpinBox):
    """Qt's spin box with the same indicator shape as the styled combo box."""

    def paintEvent(self, event):
        super().paintEvent(event)
        option = QStyleOptionSpinBox()
        self.initStyleOption(option)
        step = QSpinBox.StepEnabledFlag
        arrows = []
        for control, up, direction in ((QStyle.SubControl.SC_SpinBoxUp, True, step.StepUpEnabled),
                                        (QStyle.SubControl.SC_SpinBoxDown, False, step.StepDownEnabled)):
            area = self.style().subControlRect(QStyle.ComplexControl.CC_SpinBox, option, control, self)
            arrows.append((area, up, self.isEnabled() and bool(option.stepEnabled & direction)))
        _draw_chevrons(self, arrows)


def _draw_chevrons(widget, arrows):
    painter = QPainter(widget)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    for area, upward, enabled in arrows:
        if area.isEmpty():
            continue
        painter.setPen(QPen(QColor(SECONDARY_TEXT if enabled else '#8795a4'), 1.4,
                            cap=Qt.PenCapStyle.RoundCap, join=Qt.PenJoinStyle.RoundJoin))
        center = QRectF(area).center()
        x, y = center.x(), center.y()
        direction = -1 if upward else 1
        painter.drawPolyline(QPolygonF([QPointF(x - 3.5, y - direction), QPointF(x, y + 2 * direction),
                                        QPointF(x + 3.5, y - direction)]))
    painter.end()


def apply_light_theme(app: QApplication) -> None:
    """Use Qt's cross-platform widgets and explicit active/inactive/disabled colors."""
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    app.setStyle("Fusion")
    app.setWindowIcon(application_icon())
    palette = QPalette()
    colors = {
        "Window": BACKGROUND, "WindowText": TEXT,
        "Base": SURFACE, "AlternateBase": '#f1f5f8', "Text": TEXT,
        "Button": '#edf2f7', "ButtonText": TEXT,
        "Light": SURFACE, "Midlight": '#eef2f6', "Mid": '#b6bec8',
        "Dark": '#788390', "Shadow": '#4b5563', "BrightText": SURFACE,
        "Highlight": BLUE, "HighlightedText": SURFACE, "Accent": BLUE,
        "ToolTipBase": '#fffde7', "ToolTipText": TEXT,
        "Link": '#175da8', "LinkVisited": '#70469b', "PlaceholderText": SECONDARY_TEXT,
    }
    for role, color in colors.items():
        palette.setColor(getattr(QPalette.ColorRole, role), QColor(color))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text,
                 QPalette.ColorRole.ButtonText, QPalette.ColorRole.PlaceholderText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(DISABLED_TEXT))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Button, QColor(DISABLED_SURFACE))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Highlight, QColor("#dce3ec"))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.HighlightedText, QColor("#68717d"))
    app.setPalette(palette)
