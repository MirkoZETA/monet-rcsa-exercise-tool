"""Small viewport-anchored controls for the Network Inspector."""

from PyQt6.QtCore import QEvent, QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import QFrame, QLabel, QPushButton, QScrollArea, QVBoxLayout
from monet_gui.ui.theme import information_icon


class FloatingInspector(QFrame):
    open_requested = pyqtSignal()
    details_requested = pyqtSignal()

    def __init__(self, viewport):
        super().__init__(viewport)
        self.viewport = viewport
        self._expanded = False
        self.setObjectName("floatingInspector")
        self.setStyleSheet("""
            QFrame#floatingInspector {
                background: #ffffff; border: 1px solid #c9d1d9; border-radius: 7px;
            }
            QFrame#floatingInspector QPushButton {
                background: #f8fafc; border: 1px solid #dce4eb; border-radius: 4px;
                color: #285f88; text-align: left; padding: 3px 6px;
            }
            QFrame#floatingInspector QPushButton:hover { background: #edf3f8; }
            QFrame#floatingInspector QPushButton:focus { border: 1px solid #3977a4; }
            QFrame#floatingInspector QScrollArea,
            QFrame#floatingInspector QScrollArea QWidget {
                background: #ffffff; color: #263b50; border: 0;
            }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(5)
        self.open_button = QPushButton("Inspector", self)
        self.open_button.setIcon(information_icon())
        self.open_button.setIconSize(QSize(16, 16))
        self.open_button.setToolTip("Select a node or link to inspect its properties.")
        self.open_button.setAccessibleName("Open Network Inspector")
        self.open_button.clicked.connect(self.open_requested)
        layout.addWidget(self.open_button)
        self.title = QLabel(self)
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setWordWrap(True)
        self.title.setStyleSheet("font-weight: 600; color: #1d3145;")
        layout.addWidget(self.title)
        self.section = QLabel(self)
        self.section.setStyleSheet("color: #526579; font-weight: 600;")
        layout.addWidget(self.section)
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.body = QLabel(self.scroll)
        self.body.setTextFormat(Qt.TextFormat.PlainText)
        self.body.setWordWrap(True)
        self.body.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.body.setMargin(2)
        self.body.setStyleSheet("background: #ffffff; color: #263b50;")
        self.scroll.setWidget(self.body)
        layout.addWidget(self.scroll)
        self.details_button = QPushButton("Open Full Inspector", self)
        self.details_button.setToolTip("Open the full Network Inspector on the right.")
        self.details_button.clicked.connect(self.details_requested)
        layout.addWidget(self.details_button)
        viewport.installEventFilter(self)
        self.set_expanded(False)

    def set_content(self, title, body, *, section="", tooltip=""):
        self.title.setText(title)
        self.section.setText(section)
        self.section.setToolTip(tooltip)
        self.body.setText(body)
        self.body.setToolTip(tooltip or body)
        self.reposition()

    def set_expanded(self, expanded):
        self._expanded = expanded
        self.open_button.setVisible(not expanded)
        for widget in (self.title, self.scroll, self.details_button):
            widget.setVisible(expanded)
        self.reposition()

    def eventFilter(self, watched, event):
        if watched is self.viewport and event.type() == QEvent.Type.Resize:
            self.reposition()
        return super().eventFilter(watched, event)

    def reposition(self):
        width = self.viewport.width()
        height = self.viewport.height()
        if self._expanded:
            self.setFixedWidth(min(310, max(170, width - 24)))
            layout = self.layout()
            margins = layout.contentsMargins()
            content_width = self.width() - margins.left() - margins.right()
            heading_height = self.title.heightForWidth(content_width)
            button_height = self.details_button.sizeHint().height()
            chrome = margins.top() + margins.bottom() + 2 * layout.spacing() + heading_height + button_height
            section_height = self.section.sizeHint().height() + layout.spacing()
            show_section = bool(self.section.text()) and height - chrome >= section_height + 48
            self.section.setVisible(show_section)
            if show_section:
                chrome += section_height
            content_height = self.body.heightForWidth(content_width - 8) + 6
            self.scroll.setFixedHeight(min(max(0, content_height), max(0, height - 24 - chrome)))
        else:
            self.section.hide()
            self.setMinimumWidth(0)
            self.setMaximumWidth(16777215)
            self.adjustSize()
        self.adjustSize()
        self.move(max(0, width - self.width() - 12), max(0, min(12, height - self.height())))
