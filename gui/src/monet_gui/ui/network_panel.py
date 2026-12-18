"""Network-specific controls, session state, and Inspector context."""

from dataclasses import dataclass, replace
from pathlib import Path

from PyQt6.QtCore import QRectF, QSettings, QSignalBlocker, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (
    QButtonGroup, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
    QSizePolicy, QSplitter, QToolButton, QVBoxLayout, QWidget,
)

from monet_gui.application.active_runs import ActiveRuns
from monet_gui.application.network_results import NetworkResults
from monet_gui.application.saved_runs import SavedRun
from monet_gui.application.network_metrics import (
    MAP_METRICS, MetricSpread, decimal_text, decimal_value, difference_text,
    metric_differences, metric_spreads, normalize_metric,
)
from monet_gui.ui.topology_load_worker import TopologyLoadWorker
from monet_gui.ui.theme import (BORDER, FOCUS, HOVER, NAVY, RADIUS, SURFACE,
                               SelectionComboBox, style_button, style_form_fields, style_text)
from monet_gui.application.topology_resources import TopologyPending
from monet_gui.application.topology import TopologyError
from monet_gui.application.topology_resolver import TopologyResolver
from monet_gui.backend_contract import load_contract, local_contract_path
from monet_gui.ui.scientific_palette import (
    DEFAULT_PALETTES, NEUTRAL_COLOR, SEQUENTIAL_PALETTES, ZERO_SPREAD_NOTE, metric_color,
)
from monet_gui.ui.floating_inspector import FloatingInspector
from monet_gui.ui.floating_legend import FloatingLegend
from monet_gui.ui.network_view import NetworkView
from monet_gui.ui.topology_inspector import (
    DIFFERENCE_HELP, PERIOD_HELP, SPREAD_HELP, TopologyInspector, educational_tooltip, metric_presentation,
)

TOPOLOGY_LEGEND_NOTE = ("Nodes mark topology sites; arrows show each directed link. "
                        "Reverse and parallel links remain separate.")


@dataclass(frozen=True)
class NetworkModeState:
    mode: str = "topology"
    single: Path | None = None
    baseline: Path | None = None
    target: Path | None = None


def _eye_icon(visible: bool) -> QIcon:
    """A small platform-independent open/closed eye for the label control."""
    eye = QPainterPath()
    eye.moveTo(2.5, 12)
    eye.cubicTo(7, 5, 17, 5, 21.5, 12)
    eye.cubicTo(17, 19, 7, 19, 2.5, 12)
    icon = QIcon()
    for scale in (1, 2, 3, 4):
        pixmap = QPixmap(24 * scale, 24 * scale)
        pixmap.setDevicePixelRatio(scale)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#285f88" if visible else "#586b7b"), 1.8))
        painter.drawPath(eye)
        painter.drawEllipse(10, 10, 4, 4)
        if not visible:
            painter.setPen(QPen(QColor("#586b7b"), 2.2))
            painter.drawLine(4, 20, 20, 4)
        painter.end()
        icon.addPixmap(pixmap)
    return icon


class NetworkPanel(QWidget):
    configuration_changed = pyqtSignal()
    export_availability_changed = pyqtSignal()

    def __init__(self, active_runs: ActiveRuns, parent=None, *, contract=None, settings=None):
        super().__init__(parent)
        self.active_runs = active_runs
        self._state = NetworkModeState()
        self._rendered_runs = None
        self._export_revision = 0
        self.settings = settings if settings is not None else QSettings("MONet", "MONet GUI")
        self._palette_selectors = {}
        self._sequential_values = None
        contract = contract if contract is not None else load_contract(local_contract_path())
        self.topology_resolver = TopologyResolver(contract)
        parameter = next(p for p in contract.parameters
                         if p['id'] == self.topology_resolver.parameter_id)
        self._default_topology_id = parameter['default']
        self._topology_worker = None
        self._topology_loading = False
        self._topology_error = ""
        try:
            initial_topology = self.topology_resolver.load(self._default_topology_id)
        except TopologyError as error:
            initial_topology = None
            self._topology_error = str(error)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Each visualization tab owns its controls above its own content.
        self.toolbar = QWidget(self)
        self.toolbar.setObjectName("networkToolbar")
        self.toolbar.setStyleSheet(f"""
            QWidget#networkToolbar {{ background: {SURFACE}; }}
            QFrame#modeSegments {{ background: {HOVER}; border: 1px solid {BORDER};
                border-radius: {RADIUS + 2}px; }}
            QFrame#modeSegments QPushButton {{ background: transparent; color: {NAVY};
                border: 2px solid transparent; border-radius: {RADIUS}px;
                padding: 3px 10px; min-height: 18px; font-weight: 600; }}
            QFrame#modeSegments QPushButton:hover:!checked {{ background: #e3edf6; }}
            QFrame#modeSegments QPushButton:checked {{ background: {SURFACE}; border-color: #97b6d0;
                color: {FOCUS}; }}
            QFrame#modeSegments QPushButton:checked:hover {{ background: #f5faff; }}
            QFrame#modeSegments QPushButton:pressed {{ background: #d3e4f2; }}
            QFrame#modeSegments QPushButton:focus {{ border-color: {FOCUS}; }}
        """)
        self.toolbar_layout = bar = QGridLayout(self.toolbar)
        bar.setContentsMargins(12, 7, 12, 7)
        bar.setHorizontalSpacing(8)
        bar.setVerticalSpacing(5)
        bar.setColumnStretch(1, 1)
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_buttons = {}
        self.mode_segments = QFrame(self.toolbar)
        self.mode_segments.setObjectName("modeSegments")
        self.mode_segments.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        segment_layout = QHBoxLayout(self.mode_segments)
        segment_layout.setContentsMargins(2, 2, 2, 2)
        segment_layout.setSpacing(1)
        for mode, text in (("topology", "Topology"), ("single", "Single Run"),
                           ("compare", "Compare"), ("multi", "Multi-Run")):
            button = QPushButton(text, self.mode_segments)
            button.setCheckable(True)
            button.setProperty("mode", mode)
            self.mode_group.addButton(button)
            self.mode_buttons[mode] = button
            segment_layout.addWidget(button)
        bar.addWidget(self.mode_segments, 0, 0)
        self.mode_group.buttonClicked.connect(self._choose_mode)

        self.topology_controls = QWidget(self.toolbar)
        topology_layout = QHBoxLayout(self.topology_controls)
        topology_layout.setContentsMargins(0, 0, 0, 0)
        self.topology_selector = self._selector("Topology", self.topology_controls)
        self.topology_selector.setMaximumWidth(360)
        for entry in self.topology_resolver.entries:
            self.topology_selector.addItem(entry.label, entry.id)
        self.topology_selector.setCurrentIndex(
            self.topology_selector.findData(self._default_topology_id))
        topology_layout.addWidget(QLabel("Topology", self.topology_controls))
        topology_layout.addWidget(self.topology_selector, 1)
        topology_layout.addStretch()
        bar.addWidget(self.topology_controls, 1, 0, 1, 4)

        self.single_controls = QWidget(self.toolbar)
        single_layout = QHBoxLayout(self.single_controls)
        single_layout.setContentsMargins(0, 0, 0, 0)
        self.single_selector = self._selector("Single Run simulation", self.single_controls)
        single_layout.addWidget(QLabel("Run", self.single_controls))
        single_layout.addWidget(self.single_selector)
        self.metric_selector = self._selector("Network metric", self.single_controls)
        self._add_metric_choices(self.metric_selector, contract)
        single_layout.addWidget(QLabel("Metric", self.single_controls))
        single_layout.addWidget(self.metric_selector)
        self._add_palette_selector("single", single_layout, self.single_controls)
        bar.addWidget(self.single_controls, 1, 0, 1, 4)

        self.compare_controls = QWidget(self.toolbar)
        compare_layout = QHBoxLayout(self.compare_controls)
        compare_layout.setContentsMargins(0, 0, 0, 0)
        self.baseline_selector = self._selector("Baseline simulation", self.compare_controls)
        self.target_selector = self._selector("Target simulation", self.compare_controls)
        for text, selector in (("Baseline", self.baseline_selector), ("Target", self.target_selector)):
            compare_layout.addWidget(QLabel(text, self.compare_controls))
            compare_layout.addWidget(selector)
        self.compare_controls.setToolTip("Comparison order: Target minus Baseline.")
        self.compare_metric_selector = self._selector("Compare network metric", self.compare_controls)
        self._add_metric_choices(self.compare_metric_selector, contract, DIFFERENCE_HELP)
        compare_layout.addWidget(QLabel("Metric", self.compare_controls))
        compare_layout.addWidget(self.compare_metric_selector)
        bar.addWidget(self.compare_controls, 1, 0, 1, 4)
        self.multi_controls = QWidget(self.toolbar)
        multi_layout = QHBoxLayout(self.multi_controls)
        multi_layout.setContentsMargins(0, 0, 0, 0)
        self.multi_topology_selector = self._selector("Multi-Run topology", self.multi_controls)
        for entry in self.topology_resolver.entries:
            self.multi_topology_selector.addItem(entry.label, entry.id)
        self.multi_topology_selector.setCurrentIndex(
            self.multi_topology_selector.findData(self._default_topology_id))
        multi_layout.addWidget(QLabel("Topology", self.multi_controls))
        multi_layout.addWidget(self.multi_topology_selector)
        self.multi_metric_selector = self._selector("Multi-Run network metric", self.multi_controls)
        self._add_metric_choices(self.multi_metric_selector, contract, SPREAD_HELP)
        multi_layout.addWidget(QLabel("Metric", self.multi_controls))
        multi_layout.addWidget(self.multi_metric_selector)
        self._add_palette_selector("multi", multi_layout, self.multi_controls)
        bar.addWidget(self.multi_controls, 1, 0, 1, 4)
        self.visible_count = QLabel(self.toolbar)
        self.visible_count.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.visible_count.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        style_text(self.visible_count, 'muted')
        self._count_row = 0
        bar.addWidget(self.visible_count, 0, 1)
        layout.addWidget(self.toolbar)

        self.status_label = QLabel(self)
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet('background: #eef4f9; color: #304d63; padding: 4px 12px;')
        layout.addWidget(self.status_label)

        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        map_panel = QWidget(self.splitter)
        map_layout = QVBoxLayout(map_panel)
        map_layout.setContentsMargins(0, 0, 0, 0)
        self.network_map = NetworkView(initial_topology, map_panel)
        self.show_labels_button = QToolButton(self.toolbar)
        self.show_labels_button.setObjectName("showLabelsButton")
        self.show_labels_button.setCheckable(True)
        self.show_labels_button.setChecked(True)
        self.show_labels_button.setIconSize(QSize(22, 22))
        style_button(self.show_labels_button, compact=True)
        self.show_labels_button.toggled.connect(self._set_labels_visible)
        self._set_labels_visible(True)
        self.show_labels_checkbox = self.show_labels_button
        bar.addWidget(self.show_labels_button, 0, 2)
        self.fit_network_button = QPushButton("Fit Network", self.toolbar)
        self.fit_network_button.setObjectName("fitNetworkButton")
        self.fit_network_button.setAccessibleName("Fit Network")
        style_button(self.fit_network_button, compact=True)
        self.fit_network_button.setToolTip("Reset zoom and pan. Wheel/scroll: zoom; left or middle-button drag: pan.")
        self.fit_network_button.clicked.connect(self.network_map.fit_network)
        bar.addWidget(self.fit_network_button, 0, 3)
        map_layout.addWidget(self.network_map)
        self.floating_legend = FloatingLegend(self.network_map.viewport())
        self.metric_legend = self.floating_legend
        self.legend_title = self.floating_legend.title
        self.legend_minimum = self.floating_legend.minimum
        self.legend_maximum = self.floating_legend.maximum
        self.legend_ramp = self.floating_legend.ramp
        self.legend_note = self.floating_legend.note
        self.compare_legend_labels = self.floating_legend.identity_labels
        self.floating_legend.show()
        self.splitter.addWidget(map_panel)
        self.topology_inspector = TopologyInspector(self.network_map.topology, self.splitter,
                                                    active_runs=active_runs, contract=contract)
        # Keep Gallery's context independent of all Network scientific modes.
        self.scientific_results = self.topology_inspector.results
        self.scientific_results.topology_resolver = self.topology_resolver
        self.scientific_results.per_run_topology = True
        self.single_results = NetworkResults(None, contract, topology_resolver=self.topology_resolver)
        self.compare_results = NetworkResults(None, contract, topology_resolver=self.topology_resolver)
        self.multi_results = NetworkResults(None, contract, topology_resolver=self.topology_resolver)
        for results in (self.scientific_results, self.single_results, self.compare_results, self.multi_results):
            results.admitted_data = active_runs.scientific_data
            active_runs.scientific_discarded.connect(results.discard_run)
        self.network_map.selection_changed.connect(self.topology_inspector.show_selection)
        self.network_map.selection_changed.connect(self._selection_changed)
        self.splitter.addWidget(self.topology_inspector)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 1)
        self._splitter_initialized = False
        self._inspector_width = None
        self._inspector_state = "collapsed"
        self._selection = None
        self.inspector_action = QAction("Full Inspector", self)
        self.inspector_action.setCheckable(True)
        self.inspector_action.setToolTip("Open or minimize the full Network Inspector.")
        self.inspector_action.toggled.connect(self._set_inspector_visible)
        self.floating_inspector = FloatingInspector(self.network_map.viewport())
        self.floating_inspector.open_requested.connect(self._open_floating)
        self.floating_inspector.details_requested.connect(lambda: self._set_inspector_state("full"))
        self.floating_inspector.show()
        self.network_map.overlay_layout_requested.connect(self._place_overlays)
        self.network_map.set_label_overlays(self.floating_legend, self.floating_inspector)
        self.topology_inspector.minimize_requested.connect(lambda: self._set_inspector_state("collapsed"))
        self.topology_inspector.hide()
        layout.addWidget(self.splitter, 1)

        for field, selector in self._selectors():
            selector.currentIndexChanged.connect(
                lambda index, field=field, selector=selector: self._choose_run(field, selector.currentData())
            )
        self.topology_selector.currentIndexChanged.connect(self._choose_topology)
        self.topology_selector.activated.connect(self._choose_topology)
        self.multi_topology_selector.currentIndexChanged.connect(self._choose_multi_topology)
        self.multi_topology_selector.activated.connect(self._choose_multi_topology)
        active_runs.changed.connect(self._refresh)
        self.configuration_changed.connect(
            lambda: self.topology_inspector.set_context(self.state.mode, self.selected_runs,
                                                        multi_metric=self.selected_multi_metric)
        )
        self.configuration_changed.connect(self._refresh_map_metric)
        self.metric_selector.currentIndexChanged.connect(self._refresh_map_metric)
        self.metric_selector.currentIndexChanged.connect(self._refresh_quick)
        self.compare_metric_selector.currentIndexChanged.connect(
            lambda _: self.configuration_changed.emit()
        )
        self.multi_metric_selector.currentIndexChanged.connect(
            lambda _: self.configuration_changed.emit()
        )
        self.configuration_changed.connect(self._refresh_quick)
        self.metric_period = None
        self._configuration_warning = ""
        self._refresh()
        if initial_topology is None:
            QTimer.singleShot(0, self._choose_topology)

    def _set_labels_visible(self, visible: bool) -> None:
        self.network_map.set_labels_visible(visible)
        self.show_labels_button.setIcon(_eye_icon(visible))
        self.show_labels_button.setAccessibleName("Hide node labels" if visible else "Show node labels")
        self.show_labels_button.setToolTip(
            "Hide node labels" if visible else "Show node labels where they fit without overlaps.")

    def showEvent(self, event):
        super().showEvent(event)
        if not self._splitter_initialized:
            self._splitter_initialized = True
        if not self.active_runs.recheck():
            self._refresh()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._position_visible_count()

    def _position_visible_count(self):
        bar = self.toolbar_layout
        single_line_width = (
            bar.contentsMargins().left() + bar.contentsMargins().right() + 3 * bar.horizontalSpacing()
            + self.mode_segments.sizeHint().width() + self.show_labels_button.sizeHint().width()
            + self.fit_network_button.sizeHint().width()
            + self.visible_count.fontMetrics().horizontalAdvance(self.visible_count.text()) + 4
        )
        row = 0 if self.width() >= single_line_width else 2
        if row != self._count_row:
            self._count_row = row
            self.visible_count.setWordWrap(row == 2)
            bar.addWidget(self.visible_count, row, 0 if row else 1, 1, 4 if row else 1)

    def _set_inspector_visible(self, visible):
        self._set_inspector_state("full" if visible else "collapsed")

    def _place_overlays(self):
        # QGraphicsView can scroll viewport children along with the map.
        self.floating_legend.anchor()
        if self.floating_inspector.isVisible():
            legend = QRectF(self.floating_legend.geometry()) if self.floating_legend.isVisible() else QRectF()
            self.floating_inspector.place(legend, *self.network_map.selected_overlay_geometry())

    @property
    def inspector_state(self):
        return self._inspector_state

    def _set_inspector_state(self, state):
        if state == self._inspector_state:
            return
        was_full = self._inspector_state == "full"
        if was_full and self._splitter_initialized:
            self._inspector_width = self.splitter.sizes()[1]
        self._inspector_state = state
        full = state == "full"
        self.network_map.preserve_selection_on_empty_click = full
        self.topology_inspector.setVisible(full)
        self.floating_inspector.setVisible(not full)
        self.floating_inspector.set_expanded(state == "quick")
        with QSignalBlocker(self.inspector_action):
            self.inspector_action.setChecked(full)
        if full and self._splitter_initialized:
            available = self.splitter.width() - self.splitter.handleWidth()
            width = min(self._inspector_width or min(590, available // 2), available)
            # Qt enforces the children's minimum sizes when the saved width
            # cannot fit after a resize. The Inspector and its data stay alive.
            self.splitter.setSizes([max(1, available - width), width])
        if was_full and state == "collapsed":
            # Change state first: the ensuing selection signal must not open Quick.
            self.network_map.scene().clearSelection()

    def _open_floating(self):
        self._set_inspector_state("quick" if self._selection is not None else "full")

    def _selection_changed(self, selection):
        self._selection = selection
        if selection is None:
            self.floating_inspector.set_content("", "")
        self._refresh_quick()
        if self._inspector_state != "full":
            self._set_inspector_state("quick" if selection is not None else "collapsed")

    def _refresh_quick(self, *_):
        selection = self._selection
        if selection is None:
            return
        kind, identifier = selection
        topology = self.network_map.topology
        if kind == "node":
            node = topology.nodes[identifier]
            title = f"{node.label} · Node {identifier}"
            connected = sum(identifier in (link.source_id, link.destination_id)
                            for link in topology.links.values())
            lines = [f"Latitude: {node.latitude} · Longitude: {node.longitude}",
                     f"Connected directional links: {connected}"]
        elif kind == "link":
            link = topology.links[identifier]
            source, target = topology.nodes[link.source_id], topology.nodes[link.destination_id]
            title = f"Directed link {identifier}"
            lines = [f"{source.label} (ID {source.id}) → {target.label} (ID {target.id})",
                     f"Reported length: {link.length_km} km"]
        else:
            group = next(group for group in topology.physical_connections if group.node_ids == identifier)
            title = "Endpoint group · " + " — ".join(
                f"{topology.nodes[node_id].label} (ID {node_id})" for node_id in identifier)
            lines = ["Directional link IDs: " + ", ".join(map(str, group.directed_link_ids))]
        if self.state.mode == "topology":
            self.floating_inspector.set_content(title, "\n".join(lines), section="Topology properties")
            return
        metric = (self.selected_metric if self.state.mode == "single" else
                  self.selected_compare_metric if self.state.mode == "compare" else
                  self.selected_multi_metric)
        lines = [f"Metric: {metric.title}"]
        if kind != metric.element:
            lines.append(f"Select a {metric.element} for this metric.")
        elif not self.selected_runs:
            lines.append("Choose valid visible simulations.")
        else:
            result = self.topology_inspector.results.select(
                self.selected_runs, compare=self.state.mode == "compare")
            if result.period is None:
                lines.append(result.message or "No common positive report period.")
            else:
                lines.append(f"Report period: {result.period}")
                if self.state.mode == "single":
                    run, data = result.runs[0]
                    lines.append(f"Simulation: {self.active_runs.appearance(run).display_name}")
                    records = data.nodes if kind == "node" else data.links
                    row = records.get((result.period, identifier))
                    raw = row[metric.field] if row is not None else None
                    value = (f"{raw} {metric.unit}" if decimal_value(raw) is not None else
                             "Missing record" if row is None else "Missing/invalid numeric value")
                    lines.append(f"Reported value: {value}")
                elif self.state.mode == "compare":
                    (base_run, base_data), (target_run, target_data) = result.runs
                    for role, run, data in (("Baseline", base_run, base_data),
                                            ("Target", target_run, target_data)):
                        records = data.nodes if kind == "node" else data.links
                        row = records.get((result.period, identifier))
                        raw = row[metric.field] if row is not None else None
                        value = (f"{raw} {metric.unit}" if decimal_value(raw) is not None else
                                 "Missing record" if row is None else "Missing/invalid numeric value")
                        lines.append(f"{role} · {self.active_runs.appearance(run).display_name}: {value}")
                    base = (base_data.nodes if kind == "node" else base_data.links).get((result.period, identifier))
                    target = (target_data.nodes if kind == "node" else target_data.links).get((result.period, identifier))
                    lines.append("Target − Baseline: " + difference_text(
                        metric.field, base[metric.field] if base is not None else None,
                        target[metric.field] if target is not None else None))
                else:
                    summary = metric_spreads(result.runs, result.period, metric).get(identifier, MetricSpread())
                    lines.append(f"Included runs: {len(result.runs)} · Valid values: {summary.valid_count}")
                    if summary.spread is None:
                        lines.append("Spread unavailable: at least two valid numeric values are required.")
                    else:
                        lines.extend((f"Minimum: {decimal_text(summary.minimum)} {metric.unit}",
                                      f"Maximum: {decimal_text(summary.maximum)} {metric.unit}",
                                      f"Spread: {decimal_text(summary.spread)} {metric.difference_unit}"))
                        if summary.spread == 0:
                            lines.append(ZERO_SPREAD_NOTE)
                        names = ", ".join(self.active_runs.appearance(run).display_name for run, _ in result.runs
                                          if run.directory in summary.maximum_runs)
                        lines.append(("Unique maximum: " if len(summary.maximum_runs) == 1 else
                                      "Tied maximum: ") + names)
            if result.excluded:
                lines.append(f"Excluded unreadable runs: {len(result.excluded)}")
        _, explanation = metric_presentation(metric.element, metric.field, self.topology_inspector.results.contract)
        section, mode_help = {
            "single": ("Reported result", ""),
            "compare": ("Run comparison", DIFFERENCE_HELP),
            "multi": ("Spread across runs", SPREAD_HELP),
        }[self.state.mode]
        body = "\n".join(lines)
        self.floating_inspector.set_content(title, body, section=section,
                                            tooltip=educational_tooltip(body, explanation, mode_help, PERIOD_HELP))

    def _selector(self, name, parent):
        selector = SelectionComboBox(parent)
        style_form_fields(selector)
        selector.setProperty('elideSelection', True)
        selector.setAccessibleName(name)
        selector.setMinimumContentsLength(12)
        selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        selector.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        # A long option or the Qt combo-box size hint must not widen the workspace.
        selector.setMinimumWidth(selector.fontMetrics().horizontalAdvance("000000") + 32)
        return selector

    @staticmethod
    def _add_metric_choices(selector, contract, mode_help=""):
        role = Qt.ItemDataRole.ToolTipRole
        for metric in MAP_METRICS:
            title, explanation = metric_presentation(metric.element, metric.field, contract)
            selector.addItem(title, metric.field)
            selector.setItemData(selector.count() - 1, educational_tooltip(title, explanation, mode_help), role)
        selector.setToolTip(selector.currentData(role))
        selector.currentIndexChanged.connect(
            lambda index: selector.setToolTip(selector.itemData(index, role) or ""))

    def _add_palette_selector(self, mode, layout, parent):
        key = f"network/{mode}/palette"
        default = DEFAULT_PALETTES[mode]
        saved = self.settings.value(key, default)
        selector = SelectionComboBox(parent)
        style_form_fields(selector)
        selector.setAccessibleName("Color Palette")
        selector.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        selector.setMinimumWidth(selector.fontMetrics().horizontalAdvance("000000") + 32)
        selector.addItems(SEQUENTIAL_PALETTES)
        index = selector.findText(saved) if isinstance(saved, str) else -1
        selector.setCurrentIndex(index if index >= 0 else selector.findText(default))
        selector.currentTextChanged.connect(lambda palette: self._palette_changed(mode, key, palette))
        label = QLabel("Color Palette", parent)
        label.setBuddy(selector)
        layout.addWidget(label)
        layout.addWidget(selector)
        self._palette_selectors[mode] = selector

    def _palette_changed(self, mode, key, palette):
        self.settings.setValue(key, palette)
        if self.state.mode == mode:
            self._apply_sequential_colors()
            self._refresh_legend()

    def _apply_sequential_colors(self):
        if self._sequential_values is None:
            return
        element, values, identities = self._sequential_values
        mode = self.state.mode
        palette = self._palette_selectors[mode].currentText()
        colors = {identifier: QColor(color) for identifier, value in values.items()
                  if (color := metric_color(mode, value, palette)) is not None}
        zeros = {identifier for identifier, value in values.items() if value.sign == 0} if mode == "multi" else ()
        self.network_map.set_metric_colors(element, colors, mark_missing=True, identity_colors=identities,
                                           zero_spreads=zeros)

    def _selectors(self):
        return (("single", self.single_selector), ("baseline", self.baseline_selector),
                ("target", self.target_selector))

    @property
    def state(self) -> NetworkModeState:
        """Read-only session state. Directory identities survive appearance changes."""
        return self._state

    @property
    def selected_runs(self) -> tuple[SavedRun, ...]:
        """Effective visible runs; Compare order is (Baseline, Target).

        Invalid/incomplete selections return no runs; retained IDs remain in state.
        Topology uses no runs. Multi-Run retains matching visible runs in order.
        """
        visible = self.active_runs.visible_runs
        if self.state.mode == "topology":
            return ()
        if self.state.mode == "multi":
            return self._multi_selection()[0]
        by_directory = {run.directory: run for run in visible}
        ids = ((self.state.single,) if self.state.mode == "single"
               else (self.state.baseline, self.state.target))
        if any(identifier not in by_directory for identifier in ids) or len(set(ids)) != len(ids):
            return ()
        if self.state.mode == "compare" and by_directory[self.state.target] not in self._matching_targets():
            return ()
        return tuple(by_directory[identifier] for identifier in ids)

    def _multi_selection(self):
        matching, excluded = [], []
        topology_id = self.multi_topology_selector.currentData()
        for run in self.active_runs.visible_runs:
            try:
                if self.topology_resolver.id_for_run(run) == topology_id:
                    matching.append(run)
            except TopologyError as error:
                excluded.append((run, str(error)))
        return tuple(matching), tuple(excluded)

    def _multi_counts(self, included=0):
        return (f"Visible runs: {len(self.active_runs.visible_runs)} · "
                f"Matching: {len(self.selected_runs)} · Included: {included}")

    def _baseline_run(self):
        return next((run for run in self.active_runs.visible_runs
                     if run.directory == self.state.baseline), None)

    def _matching_targets(self):
        baseline = self._baseline_run()
        if baseline is None:
            return ()
        try:
            topology_id = self.topology_resolver.id_for_run(baseline)
        except TopologyError:
            return ()
        matches = []
        for run in self.active_runs.visible_runs:
            if run.directory == baseline.directory:
                continue
            try:
                if self.topology_resolver.id_for_run(run) == topology_id:
                    matches.append(run)
            except TopologyError:
                continue
        return tuple(matches)

    @property
    def selection_valid(self) -> bool:
        return self.state.mode == "topology" or bool(self.selected_runs)

    def _rebind_topology(self, topology_id):
        """Resolve the active graph and bind the active mode's validation context."""
        try:
            current = self.network_map.topology
            topology = (current if self.state.mode in ("compare", "multi") and current is not None
                        and current.identifier == self.topology_resolver.definition(topology_id).token
                        else self.topology_resolver.load(topology_id))
            self._topology_error = ""
            self._topology_loading = False
        except TopologyPending:
            topology = None
            self._topology_loading = True
            self._topology_error = f"Loading topology {topology_id}…"
            if self._topology_worker is None:
                worker = TopologyLoadWorker.shared(self.topology_resolver, topology_id)
                self._topology_worker = worker
                worker.completed.connect(self._topology_loaded)
                worker.launch()
        except TopologyError as error:
            self._topology_loading = False
            topology = None
            self._topology_error = str(error)
        self._apply_topology(topology)

    def _apply_topology(self, topology):
        if self.state.mode == "single":
            self.single_results.bind_topology(topology)
            self.topology_inspector.results = self.single_results
        elif self.state.mode == "compare":
            self.compare_results.bind_topology(topology)
            self.topology_inspector.results = self.compare_results
        elif self.state.mode == "multi":
            self.multi_results.bind_topology(topology)
            self.topology_inspector.results = self.multi_results
        else:
            self.topology_inspector.results = self.scientific_results
        self.topology_inspector.set_topology(topology)
        self.network_map.set_topology(topology)

    def _desired_topology(self):
        if self.state.mode == "topology":
            return self.topology_selector.currentData()
        if self.state.mode == "single":
            if not self.selected_runs:
                return None
            return self.topology_resolver.id_for_run(self.selected_runs[0])
        if self.state.mode == "compare":
            baseline = self._baseline_run()
            return self.topology_resolver.id_for_run(baseline) if baseline is not None else None
        return self.multi_topology_selector.currentData()

    def _sync_topology(self):
        try:
            desired = self._desired_topology()
        except TopologyError as error:
            self._topology_error = str(error)
            self._topology_loading = False
            self._apply_topology(None)
            return
        if desired is None:
            self._topology_error = ""
            self._topology_loading = False
            self._apply_topology(None)
        else:
            self._rebind_topology(desired)

    def _topology_loaded(self, topology_id, error):
        self._topology_worker = None
        try:
            desired = self._desired_topology()
        except TopologyError:
            desired = None
        if desired == topology_id and error:
            self._topology_loading = False
            self._topology_error = f"Topology {topology_id}: {error}"
            self._apply_topology(None)
            self._refresh(sync_topology=False)
            return
        self._refresh()

    def _choose_topology(self, *_):
        if self.state.mode != "topology":
            return
        self._refresh()

    def _choose_multi_topology(self, *_):
        if self.state.mode == "multi":
            self._refresh()

    def _choose_mode(self, button):
        self._state = replace(self.state, mode=button.property("mode"))
        self._refresh()

    def _choose_run(self, field, directory):
        self._state = replace(self.state, **{field: directory})
        self._refresh()

    def _refresh(self, *, sync_topology=True):
        self._rendered_runs = None
        self.active_runs.recheck()
        targets = self._matching_targets()
        if self.state.target is not None and self.state.target not in {run.directory for run in targets}:
            self._state = replace(self.state, target=None)
        if sync_topology:
            self._sync_topology()
        visible = self.active_runs.visible_runs
        directories = {run.directory for run in visible}
        for field, selector in self._selectors():
            selected = getattr(self.state, field)
            with QSignalBlocker(selector):
                selector.clear()
                prompt = ("Selected run unavailable"
                          if selected is not None and selected not in directories
                          else "Choose a visible run…")
                candidates = visible
                if field == "target":
                    candidates = targets
                    prompt = ("Choose a baseline first" if self._baseline_run() is None else
                              "No matching target available" if not targets else "Choose a matching target…")
                selector.addItem(prompt, None)
                for run in candidates:
                    appearance = self.active_runs.appearance(run)
                    swatch = QPixmap(12, 12)
                    swatch.fill(QColor(appearance.color))
                    selector.addItem(QIcon(swatch), appearance.display_name, run.directory)
                    selector.setItemData(selector.count() - 1,
                                         f"{appearance.display_name}\nRun ID: {run.run_id}\n{run.directory}",
                                         Qt.ItemDataRole.ToolTipRole)
                index = selector.findData(selected)
                selector.setCurrentIndex(max(0, index))
                if selected is not None and selected not in directories:
                    selector.setToolTip(f"Selected run is hidden or no longer active.\n{selected}\n"
                                        "Choose a visible run.")
                else:
                    selector.setToolTip(selector.currentText() if index <= 0 else
                                        selector.itemData(index, Qt.ItemDataRole.ToolTipRole))

        mode = self.state.mode
        self.mode_buttons[mode].setChecked(True)
        self.topology_controls.setVisible(mode == "topology")
        self.single_controls.setVisible(mode == "single")
        self.compare_controls.setVisible(mode == "compare")
        self.multi_controls.setVisible(mode == "multi")
        self.visible_count.setVisible(mode == "multi")
        if mode == "multi":
            self.visible_count.setText(self._multi_counts())
            self._position_visible_count()
        message = ""
        if not visible and mode != "topology":
            message = "No visible active runs. Add an existing run or show a run in Active Simulations."
        elif mode == "single" and not self.selection_valid:
            message = ("The selected run is hidden or no longer active. Choose a visible run."
                       if self.state.single is not None else "Choose one visible active run.")
        elif mode == "compare" and not self.selection_valid:
            if self._baseline_run() is None:
                message = "Choose a visible Baseline (Target minus Baseline)."
            elif not targets:
                message = "No matching target available for the baseline topology."
            else:
                message = "Choose a matching Target (Target minus Baseline)."
        message = self._topology_error or message
        self._configuration_warning = message
        self._set_warning(message)
        self.configuration_changed.emit()

    def _set_warning(self, message):
        self.status_label.setText(message)
        self.status_label.setVisible(bool(message))

    @property
    def selected_metric(self):
        return next(metric for metric in MAP_METRICS if metric.field == self.metric_selector.currentData())

    @property
    def selected_compare_metric(self):
        return next(metric for metric in MAP_METRICS
                    if metric.field == self.compare_metric_selector.currentData())

    @property
    def selected_multi_metric(self):
        return next(metric for metric in MAP_METRICS
                    if metric.field == self.multi_metric_selector.currentData())

    def _refresh_map_metric(self, *_):
        self._rendered_runs = None
        self._set_warning(self._configuration_warning)
        self.metric_period = None
        self._scale_available = self.state.mode != "topology"
        self._included_count = 0
        self._sequential_values = None
        self.network_map.set_metric_colors()
        for label in self.compare_legend_labels:
            label.clear()
        if self.network_map.topology is None:
            self._scale_available = False
            self.legend_title.setText("Loading topology…" if self._topology_loading else "Topology unavailable")
            self._legend_message(self._topology_error or self._configuration_warning)
            return
        single = self.state.mode == "single"
        compare = self.state.mode == "compare"
        multi = self.state.mode == "multi"
        if compare:
            self._refresh_compare_metric()
            return
        if multi:
            self._refresh_multi_metric()
            return
        if not single:
            self._rendered_runs = ()
            self.legend_title.setText(f"{self.topology_selector.currentText()} — Topology")
            self._legend_message(TOPOLOGY_LEGEND_NOTE + " Selection highlighting identifies the chosen element.")
            return
        metric = self.selected_metric
        self.legend_minimum.setText(f"Reference min: {decimal_text(metric.reference_minimum)} {metric.unit}")
        self.legend_maximum.setText(f"Reference max: {decimal_text(metric.reference_maximum)} {metric.unit}")
        self.legend_title.setText(metric.title + " — metric unavailable")
        if not self.selected_runs:
            self._legend_message("Fixed display reference, not observed extrema. "
                                 "Missing/invalid values remain uncolored. "
                                 "Choose a valid visible completed simulation to color the network.")
            return
        run = self.selected_runs[0]
        appearance = self.active_runs.appearance(run)
        # Share the Inspector's readers and validation/period-selection rules.
        result = self.topology_inspector.results.select((run,))
        if result.period is None:
            messages = [reason for _, reason in result.excluded]
            if result.message:
                messages.append(result.message)
            self.legend_title.setText(f"{metric.title} · {appearance.display_name} — metric unavailable")
            warning = "\n".join(messages)
            self._set_warning(warning)
            self._legend_message(warning)
            return
        self.metric_period = result.period
        self._rendered_runs = (run,)
        data = result.runs[0][1]
        records = data.links if metric.element == "link" else data.nodes
        normalized = {identifier: normalize_metric(metric, row[metric.field], kind="absolute")
                      for (period, identifier), row in records.items() if period == result.period}
        self._sequential_values = (metric.element, normalized, None)
        self._apply_sequential_colors()
        title = f"{metric.title} · {appearance.display_name} · Report period: {result.period}"
        self.legend_title.setText(title)
        self.legend_minimum.setText(f"Reference min: {decimal_text(metric.reference_minimum)} {metric.unit}")
        self.legend_maximum.setText(f"Reference max: {decimal_text(metric.reference_maximum)} {metric.unit}")
        self._scale_available = True
        count = len(self.network_map.link_items if metric.element == "link" else self.network_map.node_items)
        below = sum(value.status == "below_range" for value in normalized.values())
        above = sum(value.status == "above_range" for value in normalized.values())
        missing = count - sum(value.position is not None for value in normalized.values())
        description = ("No valid numeric values. Reference only, not better/worse." if missing == count else
                       "Display reference only: fixed, not observed extrema. Lower → higher, not better/worse.")
        note = (f"{description}\nGray dashed links / diamond nodes: missing ({missing}). "
                f"Below reference: {below}. Above reference: {above}.")
        if missing:
            self._set_warning(f"{missing} {metric.element} values are missing or invalid at report period {result.period}.")
        self._legend_message(note)

    def _refresh_compare_metric(self):
        metric = self.selected_compare_metric
        reference = metric.reference_maximum - metric.reference_minimum
        self.legend_minimum.setText(f"Δ ref min: −{decimal_text(reference)} {metric.difference_unit}")
        self.legend_maximum.setText(
            f"Δ ref max: +{decimal_text(reference)} {metric.difference_unit}")
        self.legend_title.setText(metric.title + " — comparison unavailable")
        if not self.selected_runs:
            self._legend_message("Δ = Target − Baseline. Blue: Baseline higher; gray: equal; "
                                 "orange: Target higher. Fixed signed reference; "
                                 "missing/invalid links are dashed; nodes are diamonds. "
                                 + self.status_label.text())
            return
        result = self.topology_inspector.results.select(self.selected_runs, compare=True)
        for label, role, run in zip(self.compare_legend_labels, ("Baseline", "Target"), self.selected_runs):
            appearance = self.active_runs.appearance(run)
            label.setText(f"{role}: {appearance.display_name}")
            label.setProperty("legendFullText", label.text())
            label.setProperty("legendIdentityToolTip",
                              f"{role}: {appearance.display_name}\n{run.directory}")
            color = QColor(appearance.color)
            foreground = "black" if color.lightness() > 128 else "white"
            label.setStyleSheet(f"background-color: {appearance.color}; color: {foreground}; padding: 4px;")
            label.show()
        if result.period is None:
            warning = "\n".join([reason for _, reason in result.excluded]
                                + ([result.message] if result.message else []))
            self._set_warning(warning)
            self._legend_message(warning)
            return
        self.metric_period = result.period
        self.legend_title.setText(f"{metric.title} · signed Δ ({metric.difference_unit}) · Report period: {result.period}")
        (baseline, base_data), (target, target_data) = result.runs
        self._rendered_runs = (baseline, target)
        differences = metric_differences(base_data, target_data, result.period, metric)
        base_color = QColor(self.active_runs.appearance(baseline).color)
        target_color = QColor(self.active_runs.appearance(target).color)
        colors, identities = {}, {}
        for identifier, delta in differences.items():
            value = normalize_metric(metric, delta, kind="difference")
            color = metric_color("compare", value)
            if color is None:
                continue
            colors[identifier] = QColor(color)
            if value.sign == 0:
                continue
            identities[identifier] = target_color if value.sign > 0 else base_color
        self.network_map.set_metric_colors(metric.element, colors, mark_missing=True,
                                           identity_colors=identities)
        self.legend_minimum.setText(f"Δ ref min: −{decimal_text(reference)} {metric.difference_unit}")
        self.legend_maximum.setText(f"Δ ref max: +{decimal_text(reference)} {metric.difference_unit}")
        self._scale_available = True
        missing = len(self.network_map.link_items if metric.element == "link" else self.network_map.node_items) - len(differences)
        if missing:
            self._set_warning(f"{missing} {metric.element} comparisons are missing or invalid at report period {result.period}.")
        self._legend_message(
            "Δ = Target − Baseline on a fixed signed reference, not observed extrema. "
            "Blue (negative): Baseline higher; gray center (zero): equal; "
            "orange (positive): Target higher. Color intensity grows with |Δ|.\n"
            "The arrow points along the physical link and keeps the Δ color. "
            "When unequal, its inset dot / a node's small filled dot uses the higher-valued run's color. "
            "Dashed/hollow gray links or diamond nodes: missing or invalid.\n"
            "Beyond either reference endpoint, the corresponding end color saturates. "
            "Higher is not necessarily better/worse."
        )

    def _refresh_multi_metric(self):
        metric = self.selected_multi_metric
        self.legend_minimum.setText(f"Spread ref min: 0 {metric.difference_unit}")
        self.legend_maximum.setText(
            f"Spread ref max: {decimal_text(metric.reference_maximum - metric.reference_minimum)} {metric.difference_unit}")
        self.legend_title.setText(metric.title + " — Multi-Run spread unavailable")
        # Use the same cached reports, compatible subset and common period as the Inspector.
        result = self.topology_inspector.results.select(self.selected_runs)
        messages = [f"Excluded {self.active_runs.appearance(run).display_name} ({run.run_id}): {reason}"
                    for run, reason in (*self._multi_selection()[1], *result.excluded)]
        if not self.active_runs.visible_runs:
            messages.append("No visible active runs. Add an existing run or show a run in Active Simulations.")
        elif not self.selected_runs:
            messages.append("No visible simulations match the selected topology.")
        if result.message:
            messages.append(result.message)
        if len(result.runs) < 2:
            messages.append("Multi-Run spread unavailable: at least two compatible readable runs are required.")
        self._included_count = len(result.runs)
        self.visible_count.setText(self._multi_counts(self._included_count))
        self._position_visible_count()
        self._set_warning("\n".join(messages))
        self.metric_period = result.period
        self.network_map.set_metric_colors(metric.element, {}, mark_missing=True,
                                           identity_colors={})
        if result.period is None or len(result.runs) < 2:
            self._legend_message("Spread = Maximum − Minimum on a fixed reference scale. "
                                 "Missing/invalid values do not count as zero.\n" + "\n".join(messages))
            return
        summaries = metric_spreads(result.runs, result.period, metric)
        self._rendered_runs = tuple(run for run, _ in result.runs)
        run_colors = {run.directory: QColor(self.active_runs.appearance(run).color) for run, _ in result.runs}
        values, identities = {}, {}
        for identifier, summary in summaries.items():
            if summary.valid_count < 2 or summary.spread is None:
                continue
            value = normalize_metric(metric, summary.spread, kind="spread")
            if value.position is None:
                continue
            values[identifier] = value
            if value.sign == 0:
                continue
            identities[identifier] = (run_colors[summary.maximum_runs[0]]
                                      if len(summary.maximum_runs) == 1 else QColor(NEUTRAL_COLOR))
        self._sequential_values = (metric.element, values, identities)
        self._apply_sequential_colors()
        self.legend_title.setText(f"{metric.title} · Spread ({metric.difference_unit}) · "
                                 f"{len(result.runs)} runs · Report period: {result.period}")
        self.legend_minimum.setText(f"Spread ref min: 0 {metric.difference_unit}")
        self.legend_maximum.setText(
            f"Spread ref max: {decimal_text(metric.reference_maximum - metric.reference_minimum)} {metric.difference_unit}")
        self._scale_available = True
        count = len(self.network_map.link_items if metric.element == "link" else self.network_map.node_items)
        missing = count - len(values)
        if missing:
            messages.append(f"{missing} {metric.element} spreads have fewer than two valid numeric values.")
            self._set_warning("\n".join(messages))
        self._legend_message(
            f"Included compatible visible runs: {len(result.runs)}. Report period: {result.period}.\n"
            "Spread = Maximum − Minimum. Color shows magnitude on a fixed reference scale, "
            "not observed extrema.\n"
            "The arrow keeps the Spread color. At positive Spread, its inset dot / a node's "
            "small filled dot identifies a unique maximum run; a gray dot means a tied maximum.\n"
            f"{ZERO_SPREAD_NOTE} Dashed/hollow links or diamond nodes: fewer than "
            "two valid values or missing/invalid. "
            "Larger Spread is not necessarily better/worse."
        )

    def _legend_message(self, text):
        self._legend_explanation = text
        self._refresh_legend()

    def _refresh_legend(self):
        mode = self.state.mode
        palette = None
        note = self._legend_explanation
        if mode in self._palette_selectors and self._scale_available:
            palette = self._palette_selectors[mode].currentText()
            style = SEQUENTIAL_PALETTES[palette]
            markers = f"{style.above[0].capitalize()} marks above reference."
            if mode == "single":
                markers = f"{style.below[0].capitalize()} marks below reference. {markers}"
            note += f"\n{palette}. {markers}"
        self.floating_legend.set_note(note)
        if mode == "topology":
            compact_title = (f"Topology · {self.topology_selector.currentText()}"
                             if self.network_map.topology is not None else
                             "Loading topology…" if self._topology_loading else "Topology unavailable")
            minimum = maximum = ""
        else:
            metric = (self.selected_metric if mode == "single" else
                      self.selected_compare_metric if mode == "compare" else
                      self.selected_multi_metric)
            period = f" · period {self.metric_period}" if self.metric_period is not None else ""
            if mode == "single":
                compact_title = metric.title + period
                minimum = f"{decimal_text(metric.reference_minimum)} {metric.unit}"
                maximum = f"{decimal_text(metric.reference_maximum)} {metric.unit}"
            else:
                label = "signed Δ" if mode == "compare" else "Spread"
                compact_title = f"{metric.label} · {label} ({metric.difference_unit})"
                compact_title += ("\nΔ = Target − Baseline" + period if mode == "compare" else
                                  f"\n{self._included_count} included "
                                  + ("run" if self._included_count == 1 else "runs") + period)
                reference = metric.reference_maximum - metric.reference_minimum
                minimum = (f"−{decimal_text(reference)} {metric.difference_unit}"
                           if mode == "compare" else f"0 {metric.difference_unit}")
                maximum = (f"{'+' if mode == 'compare' else ''}{decimal_text(reference)} "
                           f"{metric.difference_unit}")
        self.floating_legend.set_presentation(
            mode=mode, compact_title=compact_title, minimum=minimum, maximum=maximum,
            has_scale=self._scale_available, palette=palette)
        self._export_revision += 1
        self.export_availability_changed.emit()

    @property
    def export_available(self):
        return (not self._topology_loading and self.network_map.topology is not None
                and self._rendered_runs is not None)

    @property
    def export_runs(self):
        return self._rendered_runs

    def export_state(self, *, current_view):
        if not self.export_available:
            return None
        visible = {id(run) for run in self.active_runs.visible_runs}
        for run in self._rendered_runs:
            if id(run) not in visible:
                return None
            self.active_runs.check_current(run)
        view = self.network_map
        state = (self._export_revision, id(view.topology), tuple(map(id, self._rendered_runs)),
                 self.show_labels_button.isChecked())
        if not current_view:
            return state
        viewport = view.viewport()
        if not viewport.isVisible() or viewport.size().isEmpty():
            return None
        overlays = (self.floating_legend, self.floating_inspector)
        return (*state, view.viewportTransform(), viewport.size(), viewport.devicePixelRatioF(),
                self._selection, self.inspector_state, self.floating_legend.expanded,
                tuple((overlay.isVisible(), overlay.geometry(), overlay.scroll.verticalScrollBar().value())
                      for overlay in overlays))
