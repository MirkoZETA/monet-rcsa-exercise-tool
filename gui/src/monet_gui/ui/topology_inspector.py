"""Topology and reported simulation metrics, selected by stable topology IDs."""

from collections.abc import Mapping
from html import escape
import re

from PyQt6.QtCore import QEvent, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon, QPixmap, QTextCharFormat, QTextCursor
from PyQt6.QtWidgets import (
    QAbstractItemView, QFrame, QHBoxLayout, QHeaderView, QLabel, QScrollArea,
    QSizePolicy, QStyledItemDelegate, QTableWidget, QTableWidgetItem, QTextEdit, QToolButton,
    QVBoxLayout, QWidget,
)

from monet_gui.application.network_results import LINK_METRICS, NODE_METRICS, NetworkResults
from monet_gui.application.network_metrics import (
    MAP_METRICS, MetricSpread, decimal_text, difference_text, metric_spreads,
)
from monet_gui.application.topology import Topology
from monet_gui.ui.scientific_palette import ZERO_SPREAD_NOTE
from monet_gui.ui.theme import style_table_header


DIFFERENCE_HELP = ("For numbers, subtract Baseline from Target at the displayed report period. A positive value means "
                   "the target is higher. Differences between percentages use percentage points (pp).")
SPREAD_HELP = ("Maximum minus minimum at the displayed report period across compatible simulations. "
               "Spread needs at least two valid values. Missing values are excluded. "
               "For percentages the spread is in percentage points (pp).")
PERIOD_HELP = "The latest positive report period shared by the included simulations."
_METRIC_HELP = {
    "utilization_pct": ("Percentage of all spectrum slots on this directional link that are occupied. "
                        "A fiber with more slots contributes more to this percentage."),
    "average_utilization_pct": ("Arithmetic mean of the individual fiber utilization percentages on "
                                "this directional link. Each fiber has equal weight, including idle "
                                "fibers. This averages across fibers within the report period."),
    "num_active_fibers": ("Number of fibers on this directional link with at least one occupied "
                          "spectrum slot. A powered but empty fiber is not counted."),
    "trx_count": ("Reported transceivers at this node. Each provisioned working or backup lightpath "
                  "counts one transceiver at each of its endpoints."),
    "wss_count": ("Reported wavelength-selective switches (WSS), which direct optical channels. "
                  "The simulator counts one at each endpoint of every active directional fiber."),
    "mux_demux_count": ("Reported multiplexers and demultiplexers, which combine and separate "
                        "optical channels. The simulator counts one unit at each endpoint of "
                        "every active directional fiber."),
}
_STATUS_HELP = {
    "node": "Reported simulated operating state of the node, such as Powered or Shutdown.",
    "link": ("Reported state of this directional link. Powered means its fibers are powered, "
             "Affected means powered and non-powered fibers are mixed, and Shutdown means "
             "none are powered."),
}
_METRIC_TITLES = {metric.field: metric.title for metric in MAP_METRICS}
_METRIC_TITLES["operational_state"] = "Operational status"
_TOPOLOGY_HELP = {
    "Node ID": "Identifier of this site within the topology. Use it to distinguish sites with similar names.",
    "Latitude": "Location north or south of the equator, in degrees.",
    "Longitude": "Location east or west of the prime meridian, in degrees.",
    "Connected directional links": "Incoming and outgoing link records. Reverse and parallel directions count separately.",
    "Link ID": "Identifier of one directional link record, independent of its reverse or parallel links.",
    "Reported length": "Length in kilometers recorded in the topology for this directional link.",
    "Fiber inventory": "Configured number of fibers of each type in the topology. The simulation reports active fibers separately.",
    "Endpoint group": "Link records between the same two sites, including reverse and parallel records.",
    "Group directional link IDs": "Identifiers of all the directional link records in this endpoint group.",
}


def educational_tooltip(*paragraphs):
    return "<qt>" + "<br><br>".join(escape(text).replace("\n", "<br>")
                                  for text in paragraphs if text) + "</qt>"


def metric_presentation(kind, field, contract=None):
    """Resolve labels by semantic ID and supplement the built-in explanation."""
    title = _METRIC_TITLES[field]
    explanation = _STATUS_HELP[kind] if field == "operational_state" else _METRIC_HELP[field]
    if contract is not None:
        output = next((out for out in contract.outputs if out["id"] == kind + "s"), {})
        definition = next((f for f in output.get("mapping", {}).get("fields", ()) if f["id"] == field), None)
        expected_type = ("string" if field == "operational_state" else
                         "decimal" if field.endswith("_pct") else "integer")
        expected_unit = "%" if field.endswith("_pct") else ""
        if definition and (definition["type"], definition["unit"]) == (expected_type, expected_unit):
            description = " ".join(definition["description"].split())
            short = re.sub(r"^(?:backend \S+ )?reported\s+", "", description, flags=re.IGNORECASE)
            generic = {field, definition["column"], title}
            generic = {re.sub(r"[^a-z0-9]", "", text.lower()) for text in generic}
            if short and re.sub(r"[^a-z0-9]", "", short.lower()) not in generic:
                explanation += "\nContract note: " + description
    return title, explanation


def _set_property_rows(editor, rows):
    """Show selectable label–value rows with tooltips on known properties."""
    editor.clear()
    cursor = editor.textCursor()
    value_format = QTextCharFormat()
    for row, (label, value) in enumerate(rows):
        if row:
            cursor.insertBlock()
        if label:
            label_format = QTextCharFormat()
            label_format.setFontWeight(QFont.Weight.DemiBold)
            label_format.setForeground(QColor("#1d3145"))
            if label in _TOPOLOGY_HELP:
                label_format.setToolTip(_TOPOLOGY_HELP[label])
            cursor.insertText(label + ": ", label_format)
        cursor.insertText(value, value_format)
    cursor.movePosition(QTextCursor.MoveOperation.Start)
    editor.setTextCursor(cursor)


def _attribute_text(value):
    if isinstance(value, Mapping):
        return ", ".join(f"{key}: {_attribute_text(item)}" for key, item in value.items())
    if isinstance(value, tuple):
        return ", ".join(_attribute_text(item) for item in value)
    return str(value)


class _MetricNameDelegate(QStyledItemDelegate):
    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        # The wrapping cell label draws the text. Keep the underlying item
        # available for navigation, selection and tooltips.
        option.text = ""


class TopologyInspector(QWidget):
    minimize_requested = pyqtSignal()

    def __init__(self, topology: Topology | None, parent=None, *, active_runs=None, contract=None):
        super().__init__(parent)
        self.topology = topology
        self.active_runs = active_runs
        self.results = NetworkResults(topology, contract)
        self._selection = None
        self._mode = "topology"
        self._runs = ()
        self._multi_metric = MAP_METRICS[0]
        self.selected_period = None
        self.setObjectName("networkInspector")
        self.setStyleSheet("""
            QWidget#networkInspector { background: #ffffff; border-left: 1px solid #dce4eb; }
            QLabel#inspectorTitle { color: #1d3145; font-weight: 700; }
            QLabel#inspectorSelection { color: #1d3145; font-weight: 600; }
            QLabel#inspectorPeriod { color: #526579; }
            QLabel#inspectorSpread {
                background: #f0f5fa; color: #263b50; border: 1px solid #dce4eb;
                border-radius: 4px; padding: 4px;
            }
            QTextEdit#topologyProperties, QTableWidget#inspectorMetrics {
                background: #ffffff; border: 1px solid #dce4eb; border-radius: 4px;
            }
            QTableWidget#inspectorMetrics { selection-background-color: #dcebf5; selection-color: #1d3145; }
            QToolButton#minimizeInspector, QToolButton#topologyDetails {
                background: #f8fafc; color: #285f88; border: 1px solid #b9c7d2;
                border-radius: 4px; padding: 3px 6px;
            }
            QToolButton#minimizeInspector:hover, QToolButton#topologyDetails:hover { background: #eaf2f8; }
            QToolButton#minimizeInspector:focus, QToolButton#topologyDetails:focus { border-color: #3977a4; }
        """)
        layout = QVBoxLayout(self)
        heading = QWidget(self)
        heading_layout = QHBoxLayout(heading)
        heading_layout.setContentsMargins(0, 0, 0, 0)
        title = QLabel("Network Inspector", heading)
        title.setObjectName("inspectorTitle")
        heading_layout.addWidget(title, 1)
        self.minimize_button = QToolButton(heading)
        self.minimize_button.setObjectName("minimizeInspector")
        self.minimize_button.setText("Minimize Inspector")
        self.minimize_button.setToolTip("Return to the floating Inspector control.")
        self.minimize_button.clicked.connect(self.minimize_requested)
        heading_layout.addWidget(self.minimize_button)
        layout.addWidget(heading)
        self.content_scroll = QScrollArea(self)
        self.content_scroll.setWidgetResizable(True)
        self.content_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.content_scroll.setMinimumHeight(self.fontMetrics().lineSpacing())
        content = QWidget()
        self.content_layout = QVBoxLayout(content)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_scroll.setWidget(content)
        layout.addWidget(self.content_scroll, 1)
        layout = self.content_layout
        self.selection_header = QLabel(self)
        self.selection_header.setObjectName("inspectorSelection")
        self.selection_header.setTextFormat(Qt.TextFormat.PlainText)
        self.selection_header.setWordWrap(True)
        self.selection_header.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.selection_header)
        self.details_button = QToolButton(self)
        self.details_button.setObjectName("topologyDetails")
        self.details_button.setText("Topology properties")
        self.details_button.setCheckable(True)
        self.details_button.setChecked(True)
        self.details_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        layout.addWidget(self.details_button)
        self.details = QTextEdit(self)
        self.details.setObjectName("topologyProperties")
        self.details.setReadOnly(True)
        self.details.document().setDocumentMargin(8)
        self.details.setAccessibleName("Selected topology information")
        layout.addWidget(self.details)
        self.details_button.toggled.connect(self._toggle_details)
        self._toggle_details(True)
        self.metric_message = QLabel(self)
        self.metric_message.setTextFormat(Qt.TextFormat.PlainText)
        self.metric_message.setWordWrap(True)
        layout.addWidget(self.metric_message)
        self.period_label = QLabel(self)
        self.period_label.setObjectName("inspectorPeriod")
        self.period_label.setToolTip(PERIOD_HELP)
        self.period_label.setWordWrap(True)
        layout.addWidget(self.period_label)
        self.spread_summary = QLabel(self)
        self.spread_summary.setObjectName("inspectorSpread")
        self.spread_summary.setTextFormat(Qt.TextFormat.PlainText)
        self.spread_summary.setWordWrap(True)
        self.spread_summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.spread_summary)
        self.metric_table = QTableWidget(self)
        self.metric_table.setObjectName("inspectorMetrics")
        self.metric_table.setAlternatingRowColors(True)
        self.metric_table.setItemDelegateForColumn(0, _MetricNameDelegate(self.metric_table))
        self.metric_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.metric_table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.metric_table.setWordWrap(True)
        self.metric_table.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.metric_table.verticalHeader().hide()
        style_table_header(self.metric_table.horizontalHeader())
        self.metric_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.metric_table.horizontalHeader().sectionResized.connect(self._resize_metric_rows)
        self.content_scroll.viewport().installEventFilter(self)
        layout.addWidget(self.metric_table, 1)
        # Keep captions compact. The table/details consume available space;
        # when both are hidden, the trailing spacer absorbs it instead.
        for label in (title, self.selection_header, self.metric_message, self.period_label,
                      self.spread_summary):
            policy = label.sizePolicy()
            policy.setVerticalPolicy(QSizePolicy.Policy.Fixed)
            label.setSizePolicy(policy)
        layout.addStretch()
        self.show_selection(None)

    def eventFilter(self, watched, event):
        if watched is self.content_scroll.viewport() and event.type() == QEvent.Type.Resize:
            # On short screens, make room for the whole table frame after
            # scrolling down. Its own scrollbars keep headers with the values.
            self.metric_table.setMaximumHeight(max(self.metric_table.minimumSizeHint().height(),
                                                    event.size().height()))
        return super().eventFilter(watched, event)

    def set_topology(self, topology: Topology | None):
        """Rebind topology Details; NetworkPanel supplies the mode's provider."""
        if topology is self.topology:
            return
        self.topology = topology
        self.show_selection(None)

    def _node_name(self, node_id):
        return f"{self.topology.nodes[node_id].label} (ID {node_id})"

    def show_selection(self, selection):
        """Display a node/link ID, or an endpoint group for topology inspection."""
        self._selection = selection
        self._render()

    def set_context(self, mode, runs, *, multi_metric=MAP_METRICS[0]):
        """Use NetworkPanel's effective ordered run selection without changing the map."""
        changed = mode != self._mode
        self._mode, self._runs = mode, runs
        self._multi_metric = multi_metric
        if changed:
            self.details_button.setChecked(mode == "topology")
        self._render()

    def _toggle_details(self, expanded):
        self.details.setVisible(self._mode == "topology" or self._selection is None or expanded)
        self.details_button.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)

    def _render(self):
        selection = self._selection
        self.selection_header.setVisible(selection is not None)
        self.details_button.setVisible(selection is not None and self._mode != "topology")
        full_details = self._mode == "topology" or selection is None
        self.details.setVisible(full_details or self.details_button.isChecked())
        self.content_layout.setStretchFactor(self.details, 1 if full_details else 0)
        if selection is None:
            self.selection_header.clear()
            rows = [("", "Select a node or link to inspect its topology information.")]
        elif selection[0] == "node":
            node = self.topology.nodes[selection[1]]
            self.selection_header.setText(f"{node.label} — Node ID: {node.id}")
            connected = sum(node.id in (link.source_id, link.destination_id)
                            for link in self.topology.links.values())
            rows = [("", node.label), ("Node ID", str(node.id)),
                    ("Latitude", str(node.latitude)), ("Longitude", str(node.longitude)),
                    ("Connected directional links", str(connected))]
            for key, value in node.attributes.items():
                if key not in ("id", "label", "latitude", "longitude"):
                    rows.append((key, _attribute_text(value)))
        elif selection[0] == "link":
            link = self.topology.links[selection[1]]
            connection = next(group for group in self.topology.physical_connections
                              if link.id in group.directed_link_ids)
            direction = f"{self._node_name(link.source_id)} → {self._node_name(link.destination_id)}"
            self.selection_header.setText(f"Directed link ID: {link.id}\n{direction}")
            rows = [("Link ID", str(link.id)), ("", direction),
                    ("Reported length", f"{link.length_km} km")]
            for key, value in link.attributes.items():
                if key not in ("id", "src", "dst", "length"):
                    rows.append(("Fiber inventory" if key == "fibers" else key, _attribute_text(value)))
            rows.extend([("", ""), ("Endpoint group", " — ".join(map(self._node_name, connection.node_ids))),
                         ("Group directional link IDs", ", ".join(map(str, connection.directed_link_ids))),
                         ("", "An endpoint group does not necessarily represent one physical cable.")])
        else:
            connection = next(connection for connection in self.topology.physical_connections
                              if connection.node_ids == selection[1])
            self.selection_header.setText(
                "Endpoint group\n" + " — ".join(map(self._node_name, connection.node_ids))
            )
            rows = [("Endpoint group", " — ".join(map(self._node_name, connection.node_ids))),
                    ("", "Directional records are listed separately."),
                    ("", "An endpoint group does not necessarily represent one physical cable.")]
            for link_id in connection.directed_link_ids:
                link = self.topology.links[link_id]
                rows.extend([("", ""), ("Link ID", str(link.id)),
                             ("", f"{self._node_name(link.source_id)} → {self._node_name(link.destination_id)}"),
                             ("Reported length", f"{link.length_km} km")])
                for key, value in link.attributes.items():
                    if key not in ("id", "src", "dst", "length"):
                        rows.append(("Fiber inventory" if key == "fibers" else key, _attribute_text(value)))
        _set_property_rows(self.details, rows)

        self._render_metrics()

    def _run_name(self, run):
        return self.active_runs.appearance(run).display_name if self.active_runs else run.run_id

    def _render_metrics(self):
        self.selected_period = None
        self.metric_table.clear()
        self.metric_table.setRowCount(0)
        self.metric_table.setColumnCount(0)
        for widget in (self.metric_table, self.metric_message, self.period_label, self.spread_summary):
            widget.hide()
        if self._mode == "topology" or self._selection is None:
            return
        if self._mode == "multi":
            self.spread_summary.setText(f"{self._multi_metric.title} — Spread unavailable.")
            _, explanation = metric_presentation(self._multi_metric.element, self._multi_metric.field,
                                                 self.results.contract)
            self.spread_summary.setToolTip(educational_tooltip(explanation, SPREAD_HELP))
            self.spread_summary.show()
        self.metric_message.show()
        if not self._runs:
            self.metric_message.setText("Choose valid visible simulations using the Network controls.")
            return
        result = self.results.select(self._runs, compare=self._mode == "compare")
        messages = [f"Excluded {self._run_name(run)} ({run.run_id}): {reason}"
                    for run, reason in result.excluded]
        if result.message:
            messages.append(result.message)
        self.metric_message.setText("\n".join(messages))
        self.metric_message.setVisible(bool(messages))
        if result.period is None:
            return
        self.selected_period = result.period
        self.period_label.setText(f"Report period: {result.period} (latest common positive period)")
        self.period_label.show()
        if self._mode == "multi":
            self._render_spread_summary(result)
        kind, identifier = self._selection
        metric_kind = "node" if kind == "node" else "link"
        presentations = {field: metric_presentation(metric_kind, field, self.results.contract)
                         for field in (NODE_METRICS if kind == "node" else LINK_METRICS)}
        if kind == "node":
            rows = [(identifier, metric, "") for metric in NODE_METRICS]
        else:
            link_ids = ((identifier,) if kind == "link" else
                        next(group.directed_link_ids for group in self.topology.physical_connections
                             if group.node_ids == identifier))
            rows = []
            for link_id in link_ids:
                link = self.topology.links[link_id]
                direction = f"Link {link_id}: {link.source_id} → {link.destination_id}"
                for metric in LINK_METRICS:
                    rows.append((link_id, metric, direction))
        self.metric_table.setRowCount(len(rows))
        comparing = self._mode == "compare"
        self.metric_table.setColumnCount(1 + len(result.runs) + int(comparing))
        self.metric_table.horizontalHeader().setStretchLastSection(len(result.runs) == 1)
        self.metric_table.setHorizontalHeaderItem(0, QTableWidgetItem("Reported metric"))
        for column, (run, data) in enumerate(result.runs, 1):
            role = ("Baseline\n" if column == 1 else "Target\n") if self._mode == "compare" else ""
            header = QTableWidgetItem(role + self._run_name(run))
            header.setToolTip(f"Run ID: {run.run_id}\n{run.directory}")
            if self.active_runs:
                color = QColor(self.active_runs.appearance(run).color)
                swatch = QPixmap(12, 12)
                swatch.fill(color)
                header.setIcon(QIcon(swatch))
            self.metric_table.setHorizontalHeaderItem(column, header)
            self.metric_table.setColumnWidth(column, 108)
            records = data.nodes if kind == "node" else data.links
            for row_number, (record_id, metric, _) in enumerate(rows):
                record = records.get((result.period, record_id))
                value = (data.raw_cell(metric_kind + "s", result.period, record_id, metric)
                         if record is not None else "Missing record")
                item = QTableWidgetItem(value if value != "" else "(empty cell)")
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                title, explanation = presentations[metric]
                cell = (f"{title}: {item.text()}" if record is not None else
                        f"No {metric_kind} record for ID {record_id} at period {result.period}.")
                item.setToolTip(educational_tooltip(cell, explanation))
                self.metric_table.setItem(row_number, column, item)
        if comparing:
            column = 1 + len(result.runs)
            header = QTableWidgetItem("Δ\nTarget − Baseline")
            header.setToolTip(DIFFERENCE_HELP + " Operational states are compared for equality.")
            self.metric_table.setHorizontalHeaderItem(column, header)
            self.metric_table.setColumnWidth(column, 132)
            baseline, target = (data.nodes if kind == "node" else data.links for _, data in result.runs)
            for row_number, (record_id, metric, _) in enumerate(rows):
                base = baseline.get((result.period, record_id))
                other = target.get((result.period, record_id))
                text = difference_text(metric, base[metric] if base is not None else None,
                                       other[metric] if other is not None else None)
                item = QTableWidgetItem(text)
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                item.setToolTip(educational_tooltip(text, "Compares the two reported states for equality."
                                                    if metric == "operational_state" else DIFFERENCE_HELP))
                self.metric_table.setItem(row_number, column, item)
        for row_number, (_, metric, direction) in enumerate(rows):
            title, explanation = presentations[metric]
            label = f"{direction}\n{title}" if direction else title
            tip = educational_tooltip(label, explanation)
            item = QTableWidgetItem(label)
            item.setToolTip(tip)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.metric_table.setItem(row_number, 0, item)
            # Native delegates may elide a second line or a long field name.
            caption = QLabel(label if kind == "connection" else title, self.metric_table)
            caption.setTextFormat(Qt.TextFormat.PlainText)
            caption.setWordWrap(True)
            caption.setMargin(4)
            caption.setToolTip(tip)
            caption.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self.metric_table.setCellWidget(row_number, 0, caption)
        self.metric_table.setColumnWidth(0, 196)
        self.metric_table.show()
        self._resize_metric_rows(0, 0, self.metric_table.columnWidth(0))

    def _resize_metric_rows(self, section, _old_width, width):
        if section == 0:
            for row in range(self.metric_table.rowCount()):
                caption = self.metric_table.cellWidget(row, 0)
                if caption is not None:
                    self.metric_table.setRowHeight(row, caption.heightForWidth(max(1, width - 2)) + 2)

    def _render_spread_summary(self, result):
        metric = self._multi_metric
        if len(result.runs) < 2:
            self.spread_summary.setText(
                f"{metric.title} — Spread unavailable: at least two compatible readable runs are required.")
            return
        kind, identifier = self._selection
        if kind not in (metric.element, "connection") or (kind == "connection" and metric.element != "link"):
            self.spread_summary.setText(f"{metric.title} — Select a {metric.element} to inspect its spread.")
            return
        identifiers = (identifier,) if kind != "connection" else next(
            group.directed_link_ids for group in self.topology.physical_connections if group.node_ids == identifier)
        summaries = metric_spreads(result.runs, result.period, metric)
        names = {run.directory: self._run_name(run) for run, _ in result.runs}
        lines = [metric.title]
        for identifier in identifiers:
            summary = summaries.get(identifier, MetricSpread())
            lines.append(f"{metric.element.capitalize()} {identifier} · Valid values: {summary.valid_count} of {len(result.runs)}")
            if summary.spread is None:
                lines.append("Spread unavailable: at least two valid numeric values are required.")
                continue
            lines.append(f"Minimum: {decimal_text(summary.minimum)} {metric.unit} · "
                         f"Maximum: {decimal_text(summary.maximum)} {metric.unit} · "
                         f"Spread: {decimal_text(summary.spread)} {metric.difference_unit}")
            if summary.spread == 0:
                lines.append(ZERO_SPREAD_NOTE)
            maxima = ", ".join(names[directory] for directory in summary.maximum_runs)
            lines.append(("Unique maximum: " if len(summary.maximum_runs) == 1 else "Tied maximum: ") + maxima)
        self.spread_summary.setText("\n".join(lines))
