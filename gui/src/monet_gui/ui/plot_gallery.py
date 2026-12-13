"""Vertically stacked scientific sections with responsive, interactive plot cards."""

from collections.abc import Iterable

from PyQt6.QtCore import QEvent, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame, QGridLayout, QLabel, QPushButton, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

from monet_gui.ui.plot_registry import PlotSpec


class _ElidedLabel(QLabel):
    """One readable line, with complete text retained for tooltips and accessibility."""

    def __init__(self, text: str, parent: QWidget, name: str):
        super().__init__(parent)
        self.full_text = text
        self.setObjectName(name)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setToolTip(text)
        self.setAccessibleName(text)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        # The enclosing card owns the only mouse and keyboard action.
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def sizeHint(self):
        return QSize(160, self.fontMetrics().height() + 1)

    def minimumSizeHint(self):
        return QSize(0, self.sizeHint().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._elide()

    def _elide(self):
        self.setText(self.fontMetrics().elidedText(
            self.full_text, Qt.TextElideMode.ElideRight, self.contentsRect().width()))


class PlotCard(QPushButton):
    """One standard Qt button covering the title, description, metadata, and margins."""

    def __init__(self, spec: PlotSpec, parent=None):
        super().__init__(parent)
        self.setObjectName("plotCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(spec.title)
        metadata = spec.plot_type + (f" · {spec.units}" if spec.units else "")
        details = f"{spec.title}\n{spec.description}\n{metadata}"
        self.setAccessibleDescription(details)
        self.setToolTip(details)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(1)
        title = _ElidedLabel(spec.card_title or spec.title, self, "plotTitle")
        title.setToolTip(spec.title)
        title.setAccessibleName(spec.title)
        description = _ElidedLabel(spec.summary or spec.description, self, "plotDescription")
        description.setToolTip(spec.description)
        description.setAccessibleName(spec.description)
        layout.addWidget(title)
        layout.addWidget(description)
        layout.addWidget(_ElidedLabel(metadata, self, "plotMetadata"))

    def sizeHint(self):
        return self.layout().sizeHint()

    def minimumSizeHint(self):
        return QSize(0, self.sizeHint().height())

    def keyPressEvent(self, event):
        # QPushButton provides Space; explicitly support Enter outside a dialog.
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not event.isAutoRepeat():
                self.click()
            event.accept()
        else:
            super().keyPressEvent(event)


class PlotGallery(QWidget):
    plot_selected = pyqtSignal(str)

    MIN_CARD_WIDTH = 270
    MAX_COLUMNS = 4
    COLUMN_SPACING = 8

    def __init__(self, specs: Iterable[PlotSpec], parent=None):
        super().__init__(parent)
        self.plot_specs = tuple(specs)
        self.column_count = 0
        self.setObjectName("plotGallery")
        self.setStyleSheet("""
            QWidget#plotGallery, QWidget#plotGalleryContent { background: #ffffff; }
            QLabel#galleryTitle { color: #1d3145; font-weight: 700; }
            QLabel#galleryIntro { color: #40566a; }
            QLabel#plotCategory { color: #1d527b; font-weight: 600; }
            QPushButton#plotCard { background: #f8fafc; border: 1px solid #dce4eb; border-radius: 4px; }
            QPushButton#plotCard:hover { background: #edf3f8; border-color: #91adc2; }
            QPushButton#plotCard:focus { background: #eaf2f8; border: 2px solid #3977a4; }
            QPushButton#plotCard:pressed { background: #dceaf4; border-color: #285f88; }
            QLabel#plotTitle { color: #263b50; font-weight: 600; background: transparent; }
            QLabel#plotDescription { color: #40566a; background: transparent; }
            QLabel#plotMetadata { color: #586b7b; background: transparent; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 6, 12, 6)
        layout.setSpacing(4)
        title = QLabel("New Plot", self)
        title.setObjectName("galleryTitle")
        layout.addWidget(title)
        intro = QLabel("Choose a card for visible simulations. Hover for full scientific details.", self)
        intro.setObjectName("galleryIntro")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.scroll_area = QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.content = QWidget()
        self.content.setObjectName("plotGalleryContent")
        sections_layout = QVBoxLayout(self.content)
        sections_layout.setContentsMargins(0, 0, 0, 0)
        sections_layout.setSpacing(6)
        self.category_sections = {}
        self.category_grids = {}
        self.plot_buttons = {}
        self._category_cards = {}
        for spec in self.plot_specs:
            if spec.category not in self.category_sections:
                section = QWidget(self.content)
                section.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                section_layout = QVBoxLayout(section)
                section_layout.setContentsMargins(0, 0, 0, 0)
                section_layout.setSpacing(3)
                heading = QLabel(spec.category, section)
                heading.setObjectName("plotCategory")
                heading.setTextFormat(Qt.TextFormat.PlainText)
                heading.setWordWrap(True)
                section_layout.addWidget(heading)
                grid = QGridLayout()
                grid.setContentsMargins(0, 0, 0, 0)
                grid.setHorizontalSpacing(0)
                grid.setVerticalSpacing(4)
                section_layout.addLayout(grid)
                self.category_sections[spec.category] = section
                self.category_grids[spec.category] = grid
                self._category_cards[spec.category] = []
                sections_layout.addWidget(section)
            card = PlotCard(spec, self.category_sections[spec.category])
            card.clicked.connect(lambda checked=False, key=spec.plot_id: self.plot_selected.emit(key))
            self.plot_buttons[spec.plot_id] = card
            self._category_cards[spec.category].append(card)
        ordered_cards = [card for cards in self._category_cards.values() for card in cards]
        for previous, following in zip(ordered_cards, ordered_cards[1:]):
            QWidget.setTabOrder(previous, following)
        sections_layout.addStretch()
        self.scroll_area.setWidget(self.content)
        layout.addWidget(self.scroll_area, 1)
        # Queue changes outside Qt's resize event; one owned timer coalesces updates
        # and is safely destroyed with the gallery.
        self._reflow_timer = QTimer(self)
        self._reflow_timer.setSingleShot(True)
        self._reflow_timer.timeout.connect(self._reflow)
        self.scroll_area.viewport().installEventFilter(self)
        self._reflow()

    def eventFilter(self, watched, event):
        if watched is self.scroll_area.viewport() and event.type() == QEvent.Type.Resize:
            self._reflow_timer.start(0)
        return super().eventFilter(watched, event)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange and hasattr(self, "_reflow_timer"):
            self._reflow_timer.start(0)

    def _reflow(self):
        width = self.scroll_area.viewport().width()
        spacing = self.COLUMN_SPACING
        card_width = max(self.MIN_CARD_WIDTH, 14 * self.fontMetrics().height())
        columns = min(self.MAX_COLUMNS, max(1, (width + spacing) // (card_width + spacing)))
        if columns == self.column_count:
            return
        self.column_count = columns
        for category, grid in self.category_grids.items():
            old_columns = grid.columnCount()
            while grid.count():
                grid.takeAt(0)
            for column in range(old_columns):
                grid.setColumnStretch(column, 0)
                grid.setColumnMinimumWidth(column, 0)
            cards = self._category_cards[category]
            for index, card in enumerate(cards):
                grid.addWidget(card, index // columns, 2 * (index % columns))
            # Explicit gap columns retain spacing even beside unoccupied cells.
            # Qt would collapse automatic spacing at an empty edge column.
            for column in range(columns):
                grid.setColumnStretch(2 * column, 1)
                if column < columns - 1:
                    grid.setColumnMinimumWidth(2 * column + 1, spacing)
        self.content.layout().invalidate()
        self.content.updateGeometry()
