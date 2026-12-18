"""Vertically stacked scientific sections with responsive, interactive plot cards."""

from collections.abc import Iterable

from PyQt6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from PyQt6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu, QPushButton, QScrollArea,
    QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from monet_gui.ui.plot_registry import PlotSpec
from monet_gui.application.custom_plots import CUSTOM_CATEGORY
from monet_gui.ui.theme import (BACKGROUND, BLUE, BORDER, FOCUS, HOVER, NAVY, RADIUS, SECONDARY_TEXT,
                               SELECTED, SURFACE, style_heading)


_CREATE_SPEC = PlotSpec('create_custom', CUSTOM_CATEGORY, 'Create Custom Plot', '',
                        'Choose a CSV report, fields and chart.', 'Line, scatter, bar, histogram, box', None, lambda: None)


class _EnterToolButton(QToolButton):
    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not event.isAutoRepeat():
                if self.menu() is not None:
                    self.showMenu()
                else:
                    self.click()
            event.accept()
        else:
            super().keyPressEvent(event)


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


class _ChartGlyph(QWidget):
    """Decorative chart shapes painted in logical pixels alongside the type text."""

    def __init__(self, kind, parent):
        super().__init__(parent)
        self.kind = kind.casefold()
        self.setFixedSize(24, 24)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(SELECTED))
        painter.drawRoundedRect(QRectF(0, 0, 24, 24), 5, 5)
        painter.setPen(QPen(QColor(BLUE), 1.4, cap=Qt.PenCapStyle.RoundCap,
                            join=Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if self.kind == 'create':
            painter.drawLine(7, 12, 17, 12)
            painter.drawLine(12, 7, 12, 17)
        elif 'box' in self.kind:
            painter.drawRect(QRectF(8, 7, 8, 10))
            painter.drawLine(8, 12, 16, 12)
            painter.drawLine(12, 4, 12, 7)
            painter.drawLine(12, 17, 12, 20)
        elif 'violin' in self.kind:
            shape = QPainterPath(QPointF(12, 4))
            shape.cubicTo(13, 8, 23, 12, 12, 20)
            shape.cubicTo(1, 12, 11, 8, 12, 4)
            painter.drawPath(shape)
        elif 'bar' in self.kind or 'histogram' in self.kind:
            for x, height in ((5, 7), (10, 12), (15, 9)):
                painter.drawRect(QRectF(x, 18 - height, 4, height))
                if 'stacked' in self.kind:
                    painter.drawLine(x, 14, x + 4, 14)
        elif 'scatter' in self.kind:
            for x, y in ((7, 16), (9, 8), (13, 13), (17, 7), (17, 16)):
                painter.drawPoint(x, y)
        else:
            painter.drawPolyline(QPolygonF([QPointF(5, 17), QPointF(9, 10), QPointF(13, 13), QPointF(19, 6)]))
        painter.end()


class PlotCard(QPushButton):
    """One standard Qt button covering the title, description, metadata, and margins."""

    def __init__(self, spec: PlotSpec, parent=None, *, actions=()):
        super().__init__(parent)
        self.setObjectName("plotCard")
        is_create = spec is _CREATE_SPEC
        self.setProperty('createCard', is_create)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(spec.title)
        metadata = spec.plot_type + (f" · {spec.units}" if spec.units else "")
        details = f"{spec.title}\n{spec.description}\n{metadata}"
        self.setAccessibleDescription(details)
        self.setToolTip(details)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(10, 5, 9, 5)
        outer.setSpacing(8)
        outer.addWidget(_ChartGlyph('create' if is_create else spec.plot_type, self), 0,
                        Qt.AlignmentFlag.AlignTop)
        layout = QVBoxLayout()
        outer.addLayout(layout, 1)
        layout.setSpacing(1)
        title = _ElidedLabel(spec.card_title or spec.title, self, "plotTitle")
        title.setToolTip(spec.title)
        title.setAccessibleName(spec.title)
        description = _ElidedLabel(spec.summary or spec.description, self, "plotDescription")
        description.setToolTip(spec.description)
        description.setAccessibleName(spec.description)
        self.overflow = None
        if actions:
            heading = QHBoxLayout()
            heading.setSpacing(2)
            heading.addWidget(title, 1)
            self.overflow = button = _EnterToolButton(self)
            button.setObjectName('plotOverflow')
            button.setText('⋯')
            button.setFixedSize(24, title.sizeHint().height())
            button.setAccessibleName(f'Actions for {spec.card_title or spec.title}')
            button.setToolTip(button.accessibleName())
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            menu = QMenu(button)
            for label, callback in actions:
                menu.addAction(label, callback)
            button.setMenu(menu)
            button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            heading.addWidget(button)
            layout.addLayout(heading)
        else:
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
    custom_create = pyqtSignal()
    custom_edit = pyqtSignal(str)
    custom_delete = pyqtSignal(str)

    MIN_CARD_WIDTH = 270
    MAX_COLUMNS = 4
    COLUMN_SPACING = 8

    def __init__(self, specs: Iterable[PlotSpec], parent=None, *, custom_plots=False, expanded=None):
        super().__init__(parent)
        self._base_specs = tuple(specs)
        self.plot_specs = self._base_specs
        self.column_count = 0
        self.expanded = expanded if expanded is not None else {}
        self.setObjectName("plotGallery")
        self.setStyleSheet(f"""
            QWidget#plotGallery, QWidget#plotGalleryContent {{ background: {SURFACE}; }}
            QLabel#galleryTitle {{ color: {NAVY}; }}
            QLabel#galleryIntro {{ color: {SECONDARY_TEXT}; }}
            QToolButton#plotCategory {{ color: {BLUE}; font-weight: 600; border: 1px solid transparent;
                padding: 2px 4px; background: transparent; text-align: left; }}
            QToolButton#plotCategory:hover, QToolButton#plotCategory:focus {{
                background: {HOVER}; border-radius: {RADIUS}px; }}
            QToolButton#plotCategory:focus {{ border-color: {FOCUS}; }}
            QToolButton#plotOverflow {{ color: {BLUE}; background: transparent; border: 1px solid transparent;
                border-radius: 3px; padding: 0; }}
            QToolButton#plotOverflow:hover {{ background: {SELECTED}; }}
            QToolButton#plotOverflow:focus {{ background: {HOVER}; border-color: {FOCUS}; }}
            QToolButton#plotOverflow::menu-indicator {{ image: none; }}
            QPushButton#plotCard {{ background: {BACKGROUND}; border: 1px solid {BORDER};
                border-radius: {RADIUS + 1}px; }}
            QPushButton#plotCard[createCard="true"] {{ background: {SURFACE}; border-color: #a7bdcf; }}
            QPushButton#plotCard:hover {{ background: {HOVER}; border-color: #a5bace; }}
            QPushButton#plotCard:pressed {{ background: {SELECTED}; }}
            QPushButton#plotCard:focus {{ border: 2px solid {FOCUS}; }}
            QLabel#plotTitle {{ color: {NAVY}; font-weight: 700; background: transparent; }}
            QLabel#plotDescription {{ color: {NAVY}; background: transparent; }}
            QLabel#plotMetadata {{ color: {SECONDARY_TEXT}; background: transparent; }}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 6, 12, 6)
        layout.setSpacing(4)
        title = QLabel("New Plot", self)
        title.setObjectName("galleryTitle")
        style_heading(title, prominent=True)
        layout.addWidget(title)
        intro = QLabel("Choose a plot for visible simulations.", self)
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
        self.category_headings = {}
        if custom_plots:
            self._add_category(CUSTOM_CATEGORY)
            self.custom_notice = QLabel(self.category_sections[CUSTOM_CATEGORY])
            self.custom_notice.setObjectName("galleryIntro")
            self.custom_notice.setWordWrap(True)
            self.custom_notice.hide()
            self.category_sections[CUSTOM_CATEGORY].layout().insertWidget(1, self.custom_notice)
            self.create_custom_button = self._add_card(_CREATE_SPEC, self.custom_create.emit)
        for spec in self.plot_specs:
            if spec.category not in self.category_sections:
                self._add_category(spec.category)
            self._add_card(spec, lambda key=spec.plot_id: self.plot_selected.emit(key))
        self._update_tab_order()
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

    def _add_category(self, category):
        section = QWidget(self.content)
        section.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout = QVBoxLayout(section)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        heading = _EnterToolButton(section)
        heading.setObjectName("plotCategory")
        heading.setText(category.replace('&', '&&'))
        heading.setAccessibleName(category)
        heading.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        heading.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        heading.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        heading.setCheckable(True)
        heading.setChecked(self.expanded.get(category, True))
        layout.addWidget(heading)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(0)
        grid.setVerticalSpacing(4)
        layout.addLayout(grid)
        self.category_sections[category] = section
        self.category_grids[category] = grid
        self.category_headings[category] = heading
        self._category_cards[category] = []
        self.content.layout().addWidget(section)
        heading.toggled.connect(lambda checked: self._set_expanded(category, checked))
        self._set_expanded(category, heading.isChecked())

    def _set_expanded(self, category, expanded):
        self.expanded[category] = expanded
        heading = self.category_headings[category]
        heading.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        heading.setAccessibleDescription('Expanded' if expanded else 'Collapsed')
        for card in self._category_cards[category]:
            card.setVisible(expanded)
        if category == CUSTOM_CATEGORY and hasattr(self, 'custom_notice'):
            self.custom_notice.setVisible(expanded and bool(self.custom_notice.text()))

    def _add_card(self, spec, action, *, actions=()):
        card = PlotCard(spec, self.category_sections[spec.category], actions=actions)
        card.clicked.connect(lambda _checked: action())
        self._category_cards[spec.category].append(card)
        card.setVisible(self.expanded[spec.category])
        if spec is not _CREATE_SPEC:
            self.plot_buttons[spec.plot_id] = card
        return card

    def _update_tab_order(self):
        order = []
        for category, cards in self._category_cards.items():
            order.append(self.category_headings[category])
            for card in cards:
                order.append(card)
                if card.overflow is not None:
                    order.append(card.overflow)
        for previous, following in zip(order, order[1:]):
            QWidget.setTabOrder(previous, following)

    def set_custom_specs(self, specs, *, skipped=0):
        cards = self._category_cards[CUSTOM_CATEGORY]
        for spec, card in zip(self.plot_specs[len(self._base_specs):], cards[1:], strict=True):
            self.plot_buttons.pop(spec.plot_id)
            card.hide()
            card.deleteLater()
        del cards[1:]
        self.plot_specs = (*self._base_specs, *specs)
        self.custom_notice.setText(f'{skipped} saved custom plot entries could not be loaded.' if skipped else '')
        self._set_expanded(CUSTOM_CATEGORY, self.expanded[CUSTOM_CATEGORY])
        for spec in specs:
            key = spec.plot_id
            actions = (('Edit…', lambda key=key: self.custom_edit.emit(key)),
                       ('Delete…', lambda key=key: self.custom_delete.emit(key)))
            self._add_card(spec, lambda key=key: self.plot_selected.emit(key), actions=actions)
        self._update_tab_order()
        self._reflow(force=True)

    def eventFilter(self, watched, event):
        if watched is self.scroll_area.viewport() and event.type() == QEvent.Type.Resize:
            self._reflow_timer.start(0)
        return super().eventFilter(watched, event)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange and hasattr(self, "_reflow_timer"):
            self._reflow_timer.start(0)

    def _reflow(self, *, force=False):
        width = self.scroll_area.viewport().width()
        spacing = self.COLUMN_SPACING
        card_width = max(self.MIN_CARD_WIDTH, 14 * self.fontMetrics().height())
        columns = min(self.MAX_COLUMNS, max(1, (width + spacing) // (card_width + spacing)))
        if columns == self.column_count and not force:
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
