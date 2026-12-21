"""Offline geographic topology diagram with selection, independent of run data."""

import math
from collections import defaultdict
from itertools import combinations

from PyQt6.QtCore import QEvent, QPointF, QRectF, QSignalBlocker, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPainterPathStroker, QPen, QPolygonF, QTransform
from PyQt6.QtWidgets import (QApplication, QGraphicsEllipseItem, QGraphicsItem, QGraphicsPathItem,
                             QGraphicsPolygonItem, QGraphicsScene, QGraphicsSimpleTextItem, QGraphicsView,
                             QFrame)

from monet_gui.application.topology import Topology
from monet_gui.ui.scientific_palette import MISSING_COLOR, ZERO_SPREAD_NOTE

_GEOMETRY_TOOLTIP = 3


class _ObstacleGrid:
    """Conservative viewport buckets for the exact arrow collision tests."""

    def __init__(self):
        self._buckets = defaultdict(set)
        self._cells = {}

    @staticmethod
    def _cover(rect):
        size = 32
        columns = range(math.floor(rect.left() / size), math.floor(rect.right() / size) + 1)
        rows = range(math.floor(rect.top() / size), math.floor(rect.bottom() / size) + 1)
        return {(column, row) for column in columns for row in rows}

    def update(self, key, rect):
        cells = self._cover(rect)
        previous = self._cells.get(key, set())
        for cell in previous - cells:
            self._buckets[cell].remove(key)
        for cell in cells - previous:
            self._buckets[cell].add(key)
        self._cells[key] = cells

    def nearby(self, rect):
        return {key for cell in self._cover(rect) for key in self._buckets.get(cell, ())}


def _link_render_dimensions(zoom):
    """Device-pixel stroke and arrow length, bounded across the camera range."""
    level = math.log2(zoom)
    return (max(1.4, min(2.8, 1.7 + 0.38 * level)),
            max(6.7, min(12.3, 8.7 + 1.8 * level)))


class _NodeItem(QGraphicsEllipseItem):
    identity_color = None
    is_missing = False

    def __init__(self, *args):
        super().__init__(*args)
        self._pixel_scale = 1.0

    def update_size(self, radius, pixel_scale):
        # Keep the fixed scene position as the center while the visible glyph
        # follows a bounded device-pixel size.
        self.prepareGeometryChange()
        self._pixel_scale = pixel_scale
        self.setRect(-radius, -radius, radius * 2, radius * 2)

    def paint(self, painter, option, widget=None):
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        extra = 1.2 / self._pixel_scale if self.isSelected() else 0
        rect = self.rect().adjusted(-extra, -extra, extra, extra)
        if self.is_missing:
            painter.setBrush(QColor(MISSING_COLOR))
            center = rect.center()
            painter.drawPolygon(QPolygonF([
                QPointF(center.x(), rect.top()), QPointF(rect.right(), center.y()),
                QPointF(center.x(), rect.bottom()), QPointF(rect.left(), center.y()),
            ]))
        else:
            painter.setBrush(self.brush())
            painter.drawEllipse(rect)
            if self.identity_color is not None:
                # A small filled mark preserves run identity without a ring or
                # a border, leaving most of the metric-colored node visible.
                radius = self.rect().width() / 2
                center = QPointF(radius * 0.35, -radius * 0.35)
                dot = min(2, max(0.8, self.rect().width() * self._pixel_scale * 0.16)) / self._pixel_scale
                painter.setBrush(self.identity_color)
                painter.drawEllipse(center, dot, dot)
        painter.restore()

    def shape(self):
        path = QPainterPath()
        radius = self.rect().width() / 2
        hit_radius = max(radius + 1.2 / self._pixel_scale, 4 / self._pixel_scale)
        path.addEllipse(QRectF(-hit_radius, -hit_radius, hit_radius * 2, hit_radius * 2))
        return path

    def boundingRect(self):
        return self.shape().boundingRect()


class _LinkArrowItem(QGraphicsPolygonItem):
    """A metric-colored direction marker with an optional inset run-identity dot."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.identity_color = None
        self.setZValue(0.75)
        self.setAcceptedMouseButtons(Qt.MouseButton.LeftButton)
        self.setAcceptHoverEvents(True)

    def mousePressEvent(self, event):
        self.scene().clearSelection()
        self.owner.setSelected(True)
        event.accept()

    def shape(self):
        arrow = QPainterPath()
        arrow.addPolygon(self.polygon())
        arrow.closeSubpath()
        stroker = QPainterPathStroker()
        stroker.setWidth(3 / self.owner._pixel_scale)
        arrow.addPath(stroker.createStroke(arrow))
        arrow.setFillRule(Qt.FillRule.WindingFill)
        return arrow

    def boundingRect(self):
        return self.shape().boundingRect()

    def paint(self, painter, option, widget=None):
        super().paint(painter, option, widget)
        if self.identity_color is None or self.brush().style() == Qt.BrushStyle.NoBrush:
            return
        polygon = self.polygon()
        base = (polygon[1] + polygon[2]) / 2
        center = base + (polygon[0] - base) * 0.32
        radius = min(2.6, self.owner._arrow_pixels * 0.24) / self.owner._pixel_scale
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(self.identity_color))
        painter.drawEllipse(center, radius, radius)
        painter.restore()


class _DirectedLinkItem(QGraphicsPathItem):
    def __init__(self, path):
        super().__init__(path)
        self._pixel_scale = 1.0
        self._arrow_pixels = 8.7
        self.arrow_fraction = 0.62
        self.arrow_item = _LinkArrowItem(self)
        self.set_arrow_at(self.arrow_fraction)

    def setPen(self, pen):
        pen = QPen(pen)
        pen.setCosmetic(True)
        super().setPen(pen)
        self.arrow_item.setPen(QPen(Qt.PenStyle.NoPen))
        self.arrow_item.setBrush(pen.color())

    def update_rendering(self, path, scale, arrow_pixels):
        # Both hit shapes depend on device scale, so notify the scene before
        # replacing that scale as well as the path and arrow polygon.
        self.prepareGeometryChange()
        self.arrow_item.prepareGeometryChange()
        self._pixel_scale = scale
        self._arrow_pixels = arrow_pixels
        self.setPath(path)
        self.set_arrow_at(self.arrow_fraction)

    def set_arrow_at(self, percent):
        # Place the arrow away from the nodes, along the actual path direction.
        path = self.path()
        tip = path.pointAtPercent(percent)
        tangent = path.pointAtPercent(percent + 0.01) - path.pointAtPercent(percent - 0.01)
        length = math.hypot(tangent.x(), tangent.y())
        unit = tangent / length if length else QPointF(1, 0)
        normal = QPointF(-unit.y(), unit.x())
        length = self._arrow_pixels / self._pixel_scale
        half_width = self._arrow_pixels * 0.41 / self._pixel_scale
        self.arrowhead = QPolygonF([tip, tip - unit * length + normal * half_width,
                                   tip - unit * length - normal * half_width])
        self.arrow_item.setPolygon(self.arrowhead)
        self.update()

    def paint(self, painter, option, widget=None):
        painter.setPen(self.pen())
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(self.path())

    def use_export_strokes(self):
        # Express the fitted widths in scene units so higher DPI scales the
        # lines and hollow arrows along with their neighboring markers.
        pen = self.pen()
        pen.setCosmetic(False)
        pen.setWidthF(pen.widthF() / self._pixel_scale)
        super().setPen(pen)
        arrow_pen = self.arrow_item.pen()
        if arrow_pen.style() != Qt.PenStyle.NoPen:
            arrow_pen.setCosmetic(False)
            arrow_pen.setWidthF(arrow_pen.widthF() / self._pixel_scale)
            self.arrow_item.setPen(arrow_pen)

    def shape(self):
        stroker = QPainterPathStroker()
        stroker.setWidth(7 / self._pixel_scale)
        return stroker.createStroke(self.path())

    def boundingRect(self):
        return self.shape().boundingRect()


def _link_path(source, destination, normal, offset, lane, clearance=5):
    delta = destination - source
    distance = math.hypot(delta.x(), delta.y())
    if distance < 0.001:
        # A self-link (or coincident coordinates) still retains its own path.
        size = 24 + lane * 14
        path = QPainterPath(source + QPointF(-5, 0))
        path.cubicTo(source + QPointF(-size, -size * 2),
                     source + QPointF(size, -size * 2), source + QPointF(5, 0))
        return path
    control = (source + destination) / 2 + normal * offset * 2
    start_delta, end_delta = control - source, destination - control
    clearance = min(clearance, distance * 0.2)  # Meet the visible node marker boundary.
    start = source + start_delta / math.hypot(start_delta.x(), start_delta.y()) * clearance
    end = destination - end_delta / math.hypot(end_delta.x(), end_delta.y()) * clearance
    path = QPainterPath(start)
    path.quadTo(control, end)
    return path


class _NodeLabel(QGraphicsSimpleTextItem):
    def mousePressEvent(self, event):
        # A label is another click target for its node, never a separate selection.
        self.scene().clearSelection()
        self.parentItem().setSelected(True)
        event.accept()


class NetworkView(QGraphicsView):
    # None, ("node", node_id), or ("link", original_directed_link_id).
    selection_changed = pyqtSignal(object)
    overlay_layout_requested = pyqtSignal()
    MIN_ZOOM = 0.5
    MAX_ZOOM = 8.0

    def __init__(self, topology: Topology | None, parent=None):
        super().__init__(parent)
        self.topology = None
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._selected_item = None
        self.preserve_selection_on_empty_click = False
        self._zoom = 1.0
        self._navigated = False
        self._fitting = False
        self._pan_position = None
        self._left_press = None
        self._labels_ready = False
        self._link_scale = None
        self._link_width = _link_render_dimensions(self._zoom)[0]
        self._node_radius_scene = None
        self._labels_visible = True
        self._label_slots = {}
        self._label_overlays = ()
        self._overlay_timer = QTimer(self)
        self._overlay_timer.setSingleShot(True)
        self._overlay_timer.timeout.connect(self._overlays_changed)
        self._metric_element = None
        self._metric_colors = {}
        self._identity_colors = None
        self._zero_spreads = ()
        self._mark_missing = False
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setInteractive(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setBackgroundBrush(QColor("#ffffff"))
        self.setMinimumWidth(120)

        self.node_items = {}
        self.link_items = {}
        self.label_items = {}
        self._network_rect = QRectF(0, 0, 1, 1)
        self.scene().selectionChanged.connect(self._on_selection_changed)
        self.set_topology(topology)

    def set_topology(self, topology: Topology | None):
        """Replace scene contents, retaining the view, viewport and signal owners.

        None clears an unavailable graph. Cached model identity makes reapplying
        the current graph a no-op, including its selection and navigation.
        """
        if topology is self.topology:
            return False
        self._labels_ready = False
        self._selected_item = None
        with QSignalBlocker(self.scene()):
            self.scene().clear()
        self.topology = topology
        self.node_items = {}
        self.link_items = {}
        self.label_items = {}
        self._label_slots.clear()
        self._link_scale = None
        self._node_radius_scene = None
        self._metric_element = None
        self._metric_colors = {}
        self._identity_colors = None
        self._zero_spreads = ()
        self._mark_missing = False
        self._pan_position = self._left_press = None
        self.viewport().unsetCursor()
        self.resetTransform()
        self._network_rect = QRectF(0, 0, 1, 1)
        self.scene().setSceneRect(self._network_rect)
        self.selection_changed.emit(None)
        if topology is not None:
            self._draw_topology(topology)
        self.fit_network()
        return True

    def _draw_topology(self, topology):
        # Local equirectangular projection: east right, north up. Longitude is
        # scaled by mean latitude to account for the network latitude.
        nodes = tuple(topology.nodes.values())
        latitude = sum(node.latitude for node in nodes) / len(nodes)
        longitude = sum(node.longitude for node in nodes) / len(nodes)
        longitude_scale = math.cos(math.radians(latitude))
        positions = {
            node.id: QPointF((node.longitude - longitude) * longitude_scale * 100,
                             -(node.latitude - latitude) * 100)
            for node in nodes
        }
        self.link_items = {}
        for connection in topology.physical_connections:
            start, end = (positions[node_id] for node_id in connection.node_ids)
            delta = end - start
            distance = math.hypot(delta.x(), delta.y())
            normal = QPointF(-delta.y(), delta.x()) / distance if distance else QPointF(0, 1)
            for lane, link_id in enumerate(connection.directed_link_ids):
                link = topology.links[link_id]
                offset = (lane - (len(connection.directed_link_ids) - 1) / 2) * 16
                path = _link_path(positions[link.source_id], positions[link.destination_id],
                                  normal, offset, lane)
                item = _DirectedLinkItem(path)
                item.setPen(QPen(QColor(MISSING_COLOR), self._link_width))
                self.scene().addItem(item)
                item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
                item.setAcceptHoverEvents(True)
                item.setAcceptedMouseButtons(Qt.MouseButton.LeftButton)
                item.setData(0, link_id)
                item.setData(1, ("link", link_id))
                item.setData(2, connection.node_ids)
                source, destination = topology.nodes[link.source_id], topology.nodes[link.destination_id]
                item.setToolTip(f"Link ID: {link_id}\n{source.label} (ID {source.id}) → "
                                f"{destination.label} (ID {destination.id})")
                item.setData(_GEOMETRY_TOOLTIP, item.toolTip())
                item.arrow_item.setToolTip(item.toolTip())
                item.arrow_item.setData(0, link_id)
                item.arrow_item.setData(1, ("link", link_id))
                self.scene().addItem(item.arrow_item)
                self.link_items[link_id] = item

        self.node_items = {}
        radius = 5
        for node in nodes:
            item = _NodeItem(-radius, -radius, radius * 2, radius * 2)
            item.setPen(QPen(Qt.PenStyle.NoPen))
            item.setBrush(QBrush(QColor("#438bb5")))
            self.scene().addItem(item)
            item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
            item.setAcceptHoverEvents(True)
            item.setAcceptedMouseButtons(Qt.MouseButton.LeftButton)
            item.setToolTip(f"{node.label}\nNode ID: {node.id}")
            item.setData(_GEOMETRY_TOOLTIP, item.toolTip())
            item.setPos(positions[node.id])
            item.setZValue(1)
            item.setData(0, node.id)
            item.setData(1, ("node", node.id))
            self.node_items[node.id] = item

        # This initial layout establishes stable fit bounds. Display labels
        # are subsequently laid out in viewport pixels.
        font = QFont()
        font.setPixelSize(18)
        self.label_items = {}
        occupied = [item.sceneBoundingRect().adjusted(-2, -2, 2, 2)
                    for item in self.node_items.values()]
        for node in nodes:
            label = _NodeLabel(node.label)
            label.setFont(font)
            label.setAcceptedMouseButtons(Qt.MouseButton.LeftButton)
            self.scene().addItem(label)
            label.setBrush(QColor("#243746"))
            label.setZValue(2)
            rect = label.boundingRect()
            x, y = positions[node.id].x(), positions[node.id].y()
            # Prefer nearby labels, using the opposite side for crowded cities.
            candidates = []
            for gap in (9, 18, 30):
                candidates.extend([
                    QPointF(x + gap, y - rect.height() / 2),
                    QPointF(x - gap - rect.width(), y - rect.height() / 2),
                    QPointF(x - rect.width() / 2, y - gap - rect.height()),
                    QPointF(x - rect.width() / 2, y + gap),
                ])
            position = min(candidates, key=lambda point: sum(
                rect.translated(point).adjusted(-2, -2, 2, 2).intersects(other)
                for other in occupied
            ))
            label.setParentItem(self.node_items[node.id])
            label.setPos(position - positions[node.id])
            label.setToolTip(self.node_items[node.id].toolTip())
            occupied.append(label.sceneBoundingRect())
            self.label_items[node.id] = label
        self._place_arrows()
        self._network_rect = self.scene().itemsBoundingRect().adjusted(-30, -30, 30, 30)
        # Invisible navigation margin lets the camera pan even from the fitted view.
        self.scene().setSceneRect(self._network_rect.adjusted(
            -self._network_rect.width() * 4, -self._network_rect.height() * 4,
            self._network_rect.width() * 4, self._network_rect.height() * 4))
        for label in self.label_items.values():
            label.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
            label.setFont(self.font())
        self._labels_ready = True

    def _update_links(self):
        scale = math.hypot(self.viewportTransform().m11(), self.viewportTransform().m12())
        # The fitted view stays compact; moderate zoom grows gently and close
        # zoom stops at 16 px. The minimum zoom shrinks further so the very
        # shortest physical connections keep an exposed arrow target.
        diameter = (10 * self._zoom ** 1.15 if self._zoom < 1
                    else min(16, 10 + 3 * math.log2(self._zoom)))
        radius = diameter / (2 * scale)
        nodes_changed = (self._node_radius_scene is None
                         or not math.isclose(radius, self._node_radius_scene))
        if nodes_changed:
            self._node_radius_scene = radius
            for item in self.node_items.values():
                item.update_size(radius, scale)
        if not nodes_changed and self._link_scale is not None and math.isclose(scale, self._link_scale):
            return
        self._link_scale = scale
        # Adjacent lanes are 14–18 device pixels apart. Only the visual bend
        # changes with zoom; endpoints and node positions remain fixed.
        spacing = min(18, max(14, 10 * math.sqrt(scale))) / scale
        width, arrow_pixels = _link_render_dimensions(self._zoom)
        width_changed = not math.isclose(width, self._link_width)
        self._link_width = width
        for group in self.topology.physical_connections:
            start, end = (self.node_items[node_id].pos() for node_id in group.node_ids)
            delta = end - start
            distance = math.hypot(delta.x(), delta.y())
            normal = QPointF(-delta.y(), delta.x()) / distance if distance else QPointF(0, 1)
            for lane, link_id in enumerate(group.directed_link_ids):
                link = self.topology.links[link_id]
                offset = (lane - (len(group.directed_link_ids) - 1) / 2) * spacing
                path = _link_path(self.node_items[link.source_id].pos(), self.node_items[link.destination_id].pos(),
                                  normal, offset, lane, radius + 1 / scale)
                self.link_items[link_id].update_rendering(path, scale, arrow_pixels)
        if width_changed:
            for item in self.link_items.values():
                self._style_item(item)
        self._place_arrows()

    def _place_arrows(self):
        # Work in viewport pixels; labels are laid out afterwards around arrows.
        transform = self.viewportTransform()
        markers = [transform.map(item.mapToScene(item.shape())) for item in self.node_items.values()]
        marker_grid = _ObstacleGrid()
        for index, marker in enumerate(markers):
            marker_grid.update(index, marker.boundingRect())
        targets = {link_id: transform.map(item.arrow_item.shape()) for link_id, item in self.link_items.items()}
        probes = {}
        arrow_grid = _ObstacleGrid()
        for link_id, item in self.link_items.items():
            center = transform.map(sum(item.arrowhead, QPointF()) / 3)
            probes[link_id] = QRectF(center.x() - 1.5, center.y() - 1.5, 3, 3)
            arrow_grid.update(link_id, targets[link_id].boundingRect().united(probes[link_id]))
        for link_id, item in self.link_items.items():
            best, fewest = item.arrow_fraction, (math.inf, math.inf, math.inf)
            candidates = (item.arrow_fraction, 0.62, 0.45, 0.75, 0.3, 0.85,
                          0.2, 0.5, 0.38, 0.7, 0.9, 0.1)
            # Short crowded routes may have only a small clear interval.
            for percent in (*candidates, *(step / 100 for step in range(10, 91, 2))):
                item.set_arrow_at(percent)
                center = transform.map(sum(item.arrowhead, QPointF()) / 3)
                probe = QRectF(center.x() - 1.5, center.y() - 1.5, 3, 3)
                arrow = transform.map(item.arrow_item.shape())
                near_markers = marker_grid.nearby(probe)
                near_arrows = arrow_grid.nearby(arrow.boundingRect().united(probe))
                near_arrows.discard(link_id)
                obstacles = (
                    sum(markers[index].contains(center) for index in near_markers),
                    sum(markers[index].intersects(probe) for index in near_markers),
                    sum(targets[other_id].intersects(probe) or arrow.intersects(probes[other_id])
                        for other_id in near_arrows),
                )
                if obstacles < fewest:
                    best, fewest = percent, obstacles
                if obstacles == (0, 0, 0):
                    break
            item.set_arrow_at(best)
            item.arrow_fraction = best
            targets[link_id] = transform.map(item.arrow_item.shape())
            center = transform.map(sum(item.arrowhead, QPointF()) / 3)
            probes[link_id] = QRectF(center.x() - 1.5, center.y() - 1.5, 3, 3)
            arrow_grid.update(link_id, targets[link_id].boundingRect().united(probes[link_id]))

    def _on_selection_changed(self):
        selected = self.scene().selectedItems()
        # Qt permits Ctrl-click multi-selection; retain only the newly chosen item.
        current = next((item for item in selected if item is not self._selected_item),
                       selected[0] if selected else None)
        with QSignalBlocker(self.scene()):
            for item in selected:
                if item is not current:
                    item.setSelected(False)
        previous = self._selected_item
        self._selected_item = current
        for item in (previous, current):
            if item is None:
                continue
            self._style_item(item)
        self.selection_changed.emit(current.data(1) if current is not None else None)
        self._layout_labels()

    def set_metric_colors(self, element=None, colors=None, *, mark_missing=False, identity_colors=None,
                          zero_spreads=()):
        """Apply magnitude and optional run-identity colors; None restores topology."""
        self._metric_element = element
        self._metric_colors = colors or {}
        self._mark_missing = mark_missing
        self._identity_colors = identity_colors
        self._zero_spreads = zero_spreads
        for item in (*self.node_items.values(), *self.link_items.values()):
            self._style_item(item)

    def _style_item(self, item):
        kind, identifier = item.data(1)
        selected = item.isSelected()
        missing = (self._mark_missing and kind == self._metric_element
                   and identifier not in self._metric_colors)
        identity = (self._identity_colors.get(identifier) if self._identity_colors is not None
                    and kind == self._metric_element else None)
        base = QColor("#438bb5" if kind == "node" else MISSING_COLOR)
        if kind == self._metric_element:
            base = self._metric_colors.get(identifier, QColor(MISSING_COLOR))
        tooltip = item.data(_GEOMETRY_TOOLTIP)
        if kind == self._metric_element and identifier in self._zero_spreads:
            tooltip += "\n" + ZERO_SPREAD_NOTE
        item.setToolTip(tooltip)
        if kind == "node":
            self.label_items[identifier].setToolTip(tooltip)
            item.identity_color = identity if not missing else None
            item.is_missing = missing
            item.setPen(QPen(Qt.PenStyle.NoPen))
            item.setBrush(QBrush(base, Qt.BrushStyle.NoBrush if missing else Qt.BrushStyle.SolidPattern))
            item.update()
        else:
            item.arrow_item.setToolTip(tooltip)
            item.setPen(QPen(base, self._link_width + 1.2 if selected else self._link_width,
                             Qt.PenStyle.DashLine if missing else Qt.PenStyle.SolidLine))
            item.arrow_item.identity_color = identity if not missing else None
            if missing:
                missing_pen = QPen(base, 1.1)
                missing_pen.setCosmetic(True)
                item.arrow_item.setPen(missing_pen)
                item.arrow_item.setBrush(QBrush(base, Qt.BrushStyle.NoBrush))
            item.setZValue(0.5 if selected else 0)
            item.update()
            item.arrow_item.update()

    def set_labels_visible(self, visible):
        """Show adaptive labels or hide them without affecting topology selection."""
        self._labels_visible = visible
        self._update_labels()

    def _update_labels(self):
        if not self._labels_ready:
            return
        self._update_links()
        self._layout_labels()

    def set_label_overlays(self, *overlays):
        self._label_overlays = overlays
        for overlay in overlays:
            overlay.installEventFilter(self)
        self._layout_labels()

    def eventFilter(self, watched, event):
        if (watched in self._label_overlays
                and event.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Hide)):
            self._overlay_timer.start(0)
        return super().eventFilter(watched, event)

    def _overlays_changed(self):
        if self._navigated:
            self._layout_labels()
        else:
            self._fit_view()

    def selected_overlay_geometry(self):
        item = self._selected_item
        transform = self.viewportTransform()
        if isinstance(item, _DirectedLinkItem):
            target = transform.map(item.arrow_item.shape()).boundingRect()
            return target.adjusted(-3, -3, 3, 3), transform.map(item.shape())
        if item is not None:
            marker = transform.mapRect(item.sceneBoundingRect()).adjusted(-3, -3, 3, 3)
            return marker, None
        return QRectF(), None

    def _layout_labels(self):
        self._overlay_timer.stop()
        self.overlay_layout_requested.emit()
        if not self._labels_ready:
            return
        if not self._labels_visible:
            for label in self.label_items.values():
                label.hide()
            return
        transform = self.viewportTransform()
        inverse, _ = transform.inverted()
        viewport = QRectF(self.viewport().rect()).adjusted(4, 4, -4, -4)
        markers = {node_id: transform.mapRect(item.sceneBoundingRect()).adjusted(-2, -2, 2, 2)
                   for node_id, item in self.node_items.items()}
        # Labels must not mask the existing directional arrow click targets.
        occupied = list(markers.values()) + [
            transform.map(item.arrowhead).boundingRect().adjusted(-2, -2, 2, 2)
            for item in self.link_items.values()
        ]
        occupied.extend(QRectF(overlay.geometry()).adjusted(-2, -2, 2, 2)
                        for overlay in self._label_overlays if overlay.isVisible())
        selected = (self._selected_item.data(0) if self._selected_item is not None
                    and self._selected_item.data(1)[0] == "node" else None)
        for node_id in sorted(self.label_items, key=lambda identifier: (identifier != selected, identifier)):
            label = self.label_items[node_id]
            marker = markers[node_id]
            width, height = label.boundingRect().width(), label.boundingRect().height()
            x, y = marker.center().x(), marker.center().y()
            gap = 4
            positions = [
                QPointF(marker.right() + gap, y - height / 2),
                QPointF(marker.left() - gap - width, y - height / 2),
                QPointF(x - width / 2, marker.top() - gap - height),
                QPointF(x - width / 2, marker.bottom() + gap),
                QPointF(marker.right() + gap, marker.top() - gap - height),
                QPointF(marker.left() - gap - width, marker.top() - gap - height),
                QPointF(marker.right() + gap, marker.bottom() + gap),
                QPointF(marker.left() - gap - width, marker.bottom() + gap),
            ]
            # Retain a valid previous slot to avoid jumping during small zooms.
            previous = self._label_slots.get(node_id)
            slots = list(range(len(positions)))
            if previous is not None:
                slots.remove(previous)
                slots.insert(0, previous)
            if not viewport.contains(marker.center()):
                label.hide()
                continue
            placed = False
            for slot in slots:
                rect = QRectF(positions[slot], label.boundingRect().size())
                if viewport.contains(rect) and not any(rect.intersects(other) for other in occupied):
                    label.setPos(label.parentItem().mapFromScene(inverse.map(rect.topLeft())))
                    label.show()
                    occupied.append(rect.adjusted(-2, -2, 2, 2))
                    self._label_slots[node_id] = slot
                    placed = True
                    break
            if not placed:
                label.hide()

    @property
    def zoom_factor(self):
        return self._zoom

    def fit_network(self):
        """Reset navigation without changing the current topology selection."""
        self._zoom = 1.0
        self._navigated = False
        self._label_slots.clear()
        self._fit_view()

    def _fit_view(self):
        if self._fitting:
            return
        self._fitting = True
        try:
            self.fitInView(self._network_rect, Qt.AspectRatioMode.KeepAspectRatio)
            self._update_labels()
            if self._fit_around_overlays():
                self._update_labels()
        finally:
            self._fitting = False

    def _fit_around_overlays(self):
        """Keep the normal fit when clear, otherwise use the largest clear area."""
        if not self.node_items or not self._label_overlays:
            return False
        viewport = QRectF(self.viewport().rect()).adjusted(4, 4, -4, -4)
        overlays = [QRectF(card.geometry()).adjusted(-4, -4, 4, 4).intersected(viewport)
                    for card in self._label_overlays if card.isVisible()]
        transform = self.viewportTransform()
        targets = [transform.mapRect(item.sceneBoundingRect()) for item in self.node_items.values()]
        targets.extend(transform.map(item.arrowhead).boundingRect() for item in self.link_items.values())
        if not any(target.intersects(card) for target in targets for card in overlays):
            return False

        # With at most two cards, their edges delimit all candidate free rectangles.
        xs = sorted({viewport.left(), viewport.right(), *(x for r in overlays for x in (r.left(), r.right()))})
        ys = sorted({viewport.top(), viewport.bottom(), *(y for r in overlays for y in (r.top(), r.bottom()))})
        graph = self._network_rect
        normal_scale = transform.m11()
        origin = viewport.center()
        best = None
        for left, right in combinations(xs, 2):
            for top, bottom in combinations(ys, 2):
                area = QRectF(left, top, right - left, bottom - top)
                if any(area.intersects(card) for card in overlays):
                    continue
                scale = min(normal_scale, area.width() / graph.width(), area.height() / graph.height())
                half_width, half_height = graph.width() * scale / 2, graph.height() * scale / 2
                center = QPointF(min(max(origin.x(), left + half_width), right - half_width),
                                 min(max(origin.y(), top + half_height), bottom - half_height))
                distance = math.hypot(center.x() - origin.x(), center.y() - origin.y())
                if best is None or (scale, -distance) > best[:2]:
                    best = (scale, -distance, center)
        if best is None or best[0] <= 0:
            return False
        scale, _, center = best
        self.setTransform(QTransform.fromScale(scale, scale))
        self.centerOn(graph.center() + (origin - center) / scale)
        return True

    def detached_copy(self, size):
        """Build the fitted export scene with the same geometry and presented colors."""
        view = NetworkView(None)
        view.setFont(self.font())
        view.resize(size)
        # The detached view stays hidden, so size its viewport before fitting.
        view.viewport().resize(size)
        view.set_labels_visible(self._labels_visible)
        view.set_topology(self.topology)
        view.set_metric_colors(self._metric_element, self._metric_colors.copy(),
                               mark_missing=self._mark_missing,
                               identity_colors=(self._identity_colors.copy()
                                                if self._identity_colors is not None else None),
                               zero_spreads=tuple(self._zero_spreads))
        for item in view.link_items.values():
            item.use_export_strokes()
        return view

    def wheelEvent(self, event):
        delta = event.angleDelta().y() or event.pixelDelta().y()
        if not delta:
            event.ignore()
            return
        steps = min(30, max(-30, delta / 120))
        zoom = min(self.MAX_ZOOM, max(self.MIN_ZOOM, self._zoom * 1.2 ** steps))
        before = self.mapToScene(event.position().toPoint())
        factor = zoom / self._zoom
        self._zoom = zoom
        self.scale(factor, factor)
        after = self.mapToScene(event.position().toPoint())
        offset = after - before
        self.translate(offset.x(), offset.y())
        self._navigated = True
        self._update_labels()
        event.accept()

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        if not self._fitting:
            if self._labels_ready and self.isVisible() and (dx or dy):
                self._navigated = True
            self._update_labels()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            # Delay Qt's normal selection until release, once this is a click.
            self._left_press = event.clone()
            event.accept()
        elif event.button() == Qt.MouseButton.MiddleButton:
            self._left_press = None
            self._pan_position = event.position().toPoint()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._left_press is not None or self._pan_position is not None:
            self._update_pan(event.position().toPoint())
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseDoubleClickEvent(self, event):
        # Qt sends a double-click event instead of the second press.
        self.mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._left_press is not None:
            panned = self._update_pan(event.position().toPoint())
            press, self._left_press = self._left_press, None
            if panned:
                self._pan_position = None
                self.viewport().unsetCursor()
                event.accept()
            else:
                # Full Inspector keeps its current selection on a genuine
                # empty-space click; item clicks still follow Qt's selection path.
                if (self.preserve_selection_on_empty_click
                        and self.itemAt(press.position().toPoint()) is None
                        and self.itemAt(event.position().toPoint()) is None):
                    event.accept()
                else:
                    super().mousePressEvent(press)
                    super().mouseReleaseEvent(event)
        elif event.button() == Qt.MouseButton.MiddleButton and self._pan_position is not None:
            self._update_pan(event.position().toPoint())
            self._pan_position = None
            self.viewport().unsetCursor()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def _update_pan(self, position):
        if self._pan_position is None and self._left_press is not None:
            start = self._left_press.position().toPoint()
            if (position - start).manhattanLength() >= QApplication.startDragDistance():
                self._pan_position = start
                self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
        if self._pan_position is None:
            return False
        delta = position - self._pan_position
        self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
        self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
        self._pan_position = position
        if not delta.isNull():
            self._navigated = True
        return True

    def resizeEvent(self, event):
        # Qt can move its scrollbars while resizing a fitted view. This is
        # geometry maintenance rather than a user pan.
        fitting, self._fitting = self._fitting, True
        try:
            super().resizeEvent(event)
        finally:
            self._fitting = fitting
        if not self._navigated:
            self._fit_view()
        else:
            self._update_labels()

    def showEvent(self, event):
        fitting, self._fitting = self._fitting, True
        try:
            super().showEvent(event)
        finally:
            self._fitting = fitting
        if not self._navigated:
            self.fit_network()
        else:
            self._update_labels()
