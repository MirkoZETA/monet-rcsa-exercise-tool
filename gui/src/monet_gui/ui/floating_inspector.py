"""Small viewport-anchored controls for the Network Inspector."""

from PyQt6.QtCore import QEvent, Qt, pyqtSignal
from PyQt6.QtWidgets import QFrame, QLabel, QPushButton, QScrollArea, QVBoxLayout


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
                background: transparent; border: 0; color: #263b50;
                text-align: left; padding: 4px;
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
        self.open_button = QPushButton("ⓘ Inspector", self)
        self.open_button.setToolTip("Select a node or link to inspect its properties.")
        self.open_button.setAccessibleName("Open Network Inspector")
        self.open_button.clicked.connect(self.open_requested)
        layout.addWidget(self.open_button)
        self.title = QLabel(self)
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setWordWrap(True)
        self.title.setStyleSheet("font-weight: 600; color: #1d3145;")
        layout.addWidget(self.title)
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
        self.details_button = QPushButton("More Details →", self)
        self.details_button.setToolTip("Open the full Network Inspector on the right.")
        self.details_button.clicked.connect(self.details_requested)
        layout.addWidget(self.details_button)
        viewport.installEventFilter(self)
        self.set_expanded(False)

    def set_content(self, title, body):
        self.title.setText(title)
        self.body.setText(body)
        self.body.setToolTip(body)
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
            content_height = self.body.heightForWidth(self.width() - 24) + 6
            self.scroll.setFixedHeight(min(max(70, content_height), max(70, height - 145)))
        else:
            self.setMinimumWidth(0)
            self.setMaximumWidth(16777215)
            self.adjustSize()
        self.adjustSize()
        self.move(max(0, width - self.width() - 12), 12)
