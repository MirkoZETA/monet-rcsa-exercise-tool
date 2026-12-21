"""Clickable, viewport-anchored presentation of Network legend information."""

from PyQt6.QtCore import QEvent, QRect, QSize, QTimer, Qt
from PyQt6.QtGui import QColor, QImage, QPixmap
from PyQt6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from monet_gui.ui.scientific_palette import ZERO_SPREAD_NOTE, ramp_colors
from monet_gui.ui.theme import BORDER, FOCUS, NAVY, RADIUS, SURFACE, information_icon


class FloatingLegend(QFrame):
    def __init__(self, viewport):
        super().__init__(viewport)
        self.viewport = viewport
        self._expanded = False
        self._has_scale = False
        self.scale_colors = ()
        self._mode = "topology"
        self._press_position = None
        self._reposition_pending = False
        self.setObjectName("floatingLegend")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Network legend; click or press Enter or Space to expand")
        self.setStyleSheet(f"""
            QFrame#floatingLegend {{
                background: {SURFACE}; border: 1px solid {BORDER}; border-radius: {RADIUS + 1}px;
            }}
            QFrame#floatingLegend:focus {{ border-color: {FOCUS}; }}
            QFrame#floatingLegend QLabel {{ color: {NAVY}; background: {SURFACE}; }}
            QFrame#floatingLegend QScrollArea,
            QFrame#floatingLegend QScrollArea QWidget {{ background: {SURFACE}; border: 0; }}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(4)
        self.compact_header = QWidget(self)
        header = QHBoxLayout(self.compact_header)
        header.setContentsMargins(0, 0, 0, 0)
        self.compact_title = QLabel("Topology", self.compact_header)
        self.compact_title.setTextFormat(Qt.TextFormat.PlainText)
        self.compact_title.setWordWrap(True)
        self.compact_title.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.compact_title.setStyleSheet("font-weight: 600;")
        header.addWidget(self.compact_title, 1)
        self.info = QLabel(self.compact_header)
        self._info_icon = information_icon()
        self._update_info_icon()
        header.addWidget(self.info)
        layout.addWidget(self.compact_header)
        self.title = QLabel(self)
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setWordWrap(True)
        self.title.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.title.setMaximumHeight(3 * self.title.fontMetrics().lineSpacing() + 2)
        self.title.setStyleSheet("font-weight: 600;")
        layout.addWidget(self.title)

        self.compact_scale = QWidget(self)
        self.compact_scale.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        compact_row = QHBoxLayout(self.compact_scale)
        compact_row.setContentsMargins(0, 0, 0, 0)
        compact_row.setSpacing(4)
        self.compact_minimum = QLabel(self.compact_scale)
        self.ramp = QLabel(self.compact_scale)
        self.ramp.setFixedHeight(12)
        self.ramp.setMinimumWidth(40)
        self.ramp.setScaledContents(True)
        self.ramp.setStyleSheet("border: 1px solid #59636d;")
        self.compact_maximum = QLabel(self.compact_scale)
        compact_row.addWidget(self.compact_minimum)
        compact_row.addWidget(self.ramp, 1)
        compact_row.addWidget(self.compact_maximum)
        layout.addWidget(self.compact_scale)

        self.expanded_scale = QWidget(self)
        self.expanded_scale.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        expanded_row = QHBoxLayout(self.expanded_scale)
        expanded_row.setContentsMargins(0, 0, 0, 0)
        expanded_row.setSpacing(4)
        # Full reference captions remain available as presentation data; the
        # card uses shorter endpoint captions so the scale stays legible.
        self.minimum = QLabel(self)
        self.minimum.hide()
        self.maximum = QLabel(self)
        self.maximum.hide()
        self.expanded_minimum = QLabel(self.expanded_scale)
        self.expanded_ramp = QLabel(self.expanded_scale)
        self.expanded_ramp.setFixedHeight(12)
        self.expanded_ramp.setMinimumWidth(40)
        self.expanded_ramp.setScaledContents(True)
        self.expanded_ramp.setStyleSheet("border: 1px solid #59636d;")
        self.expanded_maximum = QLabel(self.expanded_scale)
        expanded_row.addWidget(self.expanded_minimum)
        expanded_row.addWidget(self.expanded_ramp, 1)
        expanded_row.addWidget(self.expanded_maximum)
        layout.addWidget(self.expanded_scale)

        self.identity = QWidget(self)
        self.identity.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        identity_rows = QVBoxLayout(self.identity)
        identity_rows.setContentsMargins(0, 0, 0, 0)
        identity_rows.setSpacing(3)
        self.identity_labels = []
        for _ in range(2):
            label = QLabel(self.identity)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            label.setMaximumHeight(2 * label.fontMetrics().lineSpacing() + 8)
            identity_rows.addWidget(label)
            self.identity_labels.append(label)
        layout.addWidget(self.identity)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.note = QLabel(self.scroll)
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setWordWrap(True)
        self.note.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.note.setMargin(2)
        self.scroll.setWidget(self.note)
        self.scroll.setMinimumHeight(0)
        layout.addWidget(self.scroll)

        viewport.installEventFilter(self)
        for widget in self.findChildren(QWidget):
            widget.installEventFilter(self)
        self.scroll.viewport().installEventFilter(self)
        self.scroll.verticalScrollBar().installEventFilter(self)
        self._refresh_visibility()

    @property
    def expanded(self):
        return self._expanded

    def set_presentation(self, *, mode, compact_title, minimum="", maximum="", has_scale=False,
                         palette=None):
        self._mode = mode
        self._has_scale = has_scale
        samples = ramp_colors(mode, palette)
        self.scale_colors = samples if has_scale else ()
        if samples:
            image = QImage(len(samples), 1, QImage.Format.Format_RGB32)
            for index, color in enumerate(samples):
                image.setPixelColor(index, 0, QColor(color))
            ramp = QPixmap.fromImage(image.scaled(len(samples), 12))
            self.ramp.setPixmap(ramp)
            self.expanded_ramp.setPixmap(ramp)
            hint = ("Negative: Baseline higher · 0: equal · Positive: Target higher" if mode == "compare"
                    else f"{palette} · Fixed reference scale" if palette else "Fixed reference scale")
            if mode == "multi":
                hint += "\n" + ZERO_SPREAD_NOTE
            self.ramp.setProperty("legendScaleToolTip", hint)
            self.expanded_ramp.setProperty("legendScaleToolTip", hint)
        self.title.setProperty("legendFullText", self.title.text())
        self.compact_title.setProperty("legendFullText", compact_title)
        self.compact_title.setText(compact_title)
        self.compact_minimum.setText(minimum)
        self.compact_maximum.setText(maximum)
        self.expanded_minimum.setText("Ref " + minimum)
        self.expanded_maximum.setText(maximum)
        self._refresh_visibility()

    def set_note(self, text):
        self.note.setText(text)
        self._schedule_reposition()

    def _schedule_reposition(self):
        if not self._reposition_pending:
            self._reposition_pending = True
            QTimer.singleShot(0, self._reposition_after_layout)

    def _reposition_after_layout(self):
        self._reposition_pending = False
        self.reposition()

    def toggle(self):
        self._expanded = not self._expanded
        self._refresh_visibility()
        self.setFocus()

    def _refresh_visibility(self):
        self.compact_header.setVisible(not self._expanded)
        self.title.setVisible(self._expanded)
        self.compact_scale.setVisible(not self._expanded and self._has_scale)
        self.expanded_scale.setVisible(self._expanded and self._has_scale)
        self.identity.setVisible(self._expanded and self._mode == "compare")
        self.scroll.setVisible(self._expanded)
        tip = "Click to minimize" if self._expanded else "Click to expand"
        self.setToolTip(tip)
        self.setAccessibleName("Network legend; click or press Enter or Space to "
                               + ("minimize" if self._expanded else "expand"))
        for widget in self.findChildren(QWidget):
            detail = (widget.property("legendScaleToolTip") or widget.property("legendIdentityToolTip")
                      or widget.property("legendFullText"))
            widget.setToolTip(f"{detail}\n{tip}" if detail else tip)
        self.scroll.verticalScrollBar().setToolTip("Scroll legend explanation")
        self.reposition()
        self._schedule_reposition()

    def eventFilter(self, watched, event):
        if watched is self.viewport:
            if event.type() == QEvent.Type.Resize:
                self.reposition()
                self._schedule_reposition()
        elif (watched is self.scroll.verticalScrollBar()
              and event.type() in (QEvent.Type.MouseButtonPress,
                                   QEvent.Type.MouseButtonRelease)):
            return super().eventFilter(watched, event)
        elif event.type() == QEvent.Type.Wheel:
            self._scroll_wheel(event)
            return True
        elif event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self._press_position = event.globalPosition().toPoint()
        elif event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            if self._is_click(event):
                self.toggle()
            return True
        return super().eventFilter(watched, event)

    def _update_info_icon(self):
        self.info.setPixmap(self._info_icon.pixmap(QSize(16, 16), self.devicePixelRatioF()))

    def event(self, event):
        if event.type() == QEvent.Type.DevicePixelRatioChange:
            self._update_info_icon()
        return super().event(event)

    def wheelEvent(self, event):
        self._scroll_wheel(event)

    def _scroll_wheel(self, event):
        if self._expanded:
            bar = self.scroll.verticalScrollBar()
            pixels = event.pixelDelta().y()
            if not pixels:
                pixels = round(event.angleDelta().y() * QApplication.wheelScrollLines()
                               * bar.singleStep() / 120)
            bar.setValue(bar.value() - pixels)
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_position = event.globalPosition().toPoint()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if self._is_click(event):
                self.toggle()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def _is_click(self, event):
        end = event.globalPosition().toPoint()
        start, self._press_position = self._press_position, None
        return (start is not None
                and (end - start).manhattanLength() < QApplication.startDragDistance()
                and self.rect().contains(self.mapFromGlobal(end)))

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.toggle()
            event.accept()
        else:
            super().keyPressEvent(event)

    def _viewport_margin(self):
        return min(12, self.viewport.width() // 4, self.viewport.height() // 4)

    def anchor(self):
        margin = self._viewport_margin()
        self.move(margin, max(0, self.viewport.height() - self.height() - margin))

    def reposition(self):
        width, height = self.viewport.width(), self.viewport.height()
        margin = self._viewport_margin()
        card_width = min(330, max(150, int(width * .36)), max(1, width - 2 * margin))
        if self.width() != card_width:
            self.setFixedWidth(card_width)
        if self._expanded:
            self._fit_wrapped_text(self.title, max(1, card_width - 20), 3)
        if self._expanded and self._mode == "compare":
            for label in self.identity_labels:
                self._fit_wrapped_text(label, max(1, card_width - 40), 2)
        if self._expanded:
            # Qt can wrap the title and identity labels after sizeHint() is
            # calculated. Start with its estimate, then use the actual scroll
            # position to budget all rendered chrome before final placement.
            if self.scroll.height() != 0:
                self.scroll.setFixedHeight(0)
            self.layout().activate()
            chrome = self.sizeHint().height()
            self.note.setMinimumHeight(0)
            available = max(1, height - 2 * margin)
            max_scroll_height = max(0, available - chrome)
            self.scroll.setFixedHeight(max_scroll_height)
            self.setFixedHeight(available)
            self.layout().activate()
            # The scrollbar can also narrow the note. Recheck both the actual
            # chrome and wrapped text height until the layout stops changing.
            for _ in range(5):
                chrome = self.scroll.y() + self.layout().contentsMargins().bottom()
                note_width = max(1, self.scroll.viewport().width() - 2)
                self.note.setMinimumHeight(0)
                content_height = max(28, self.note.heightForWidth(note_width) + 4)
                self.note.setMinimumHeight(content_height)
                scroll_height = min(content_height, max(0, available - chrome))
                card_height = min(available, chrome + scroll_height)
                if self.scroll.height() == scroll_height and self.height() == card_height:
                    break
                self.scroll.setFixedHeight(scroll_height)
                self.setFixedHeight(card_height)
                self.layout().activate()
        else:
            # QLabel's preferred height can omit wrapped lines inside the nested header.
            margins = self.layout().contentsMargins()
            label_width = max(1, card_width - margins.left() - margins.right()
                              - self.compact_header.layout().spacing() - self.info.sizeHint().width())
            self._fit_wrapped_text(self.compact_title, label_width, 3)
            self.compact_title.setFixedHeight(self.compact_title.heightForWidth(label_width))
            self.setMinimumHeight(0)
            self.setMaximumHeight(16777215)
            self.resize(card_width, self.layout().sizeHint().height())
        self.anchor()

    def _fit_wrapped_text(self, label, width, lines):
        full_text = label.property("legendFullText") or label.text()
        metrics = label.fontMetrics()
        bounds = QRect(0, 0, width, 10000)
        max_height = lines * metrics.lineSpacing() + 2
        if metrics.boundingRect(bounds, Qt.TextFlag.TextWordWrap, full_text).height() <= max_height:
            display_text = full_text
        else:
            low, high = 0, len(full_text)
            while low < high:
                middle = (low + high + 1) // 2
                candidate = full_text[:middle].rstrip() + "…"
                if metrics.boundingRect(bounds, Qt.TextFlag.TextWordWrap,
                                        candidate).height() <= max_height:
                    low = middle
                else:
                    high = middle - 1
            display_text = full_text[:low].rstrip() + "…"
        if label.text() != display_text:
            label.setText(display_text)
