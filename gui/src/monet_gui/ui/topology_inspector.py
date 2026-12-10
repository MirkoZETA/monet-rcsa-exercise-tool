"""Topology and reported simulation metrics, selected by stable topology IDs."""

from collections.abc import Mapping

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QAbstractItemView, QHeaderView, QLabel, QPlainTextEdit, QSizePolicy, QTableWidget,
    QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from monet_gui.application.network_results import LINK_METRICS, NODE_METRICS, NetworkResults
from monet_gui.application.network_metrics import (
    MAP_METRICS, MetricSpread, decimal_text, difference_text, metric_spreads,
)
from monet_gui.application.topology import Topology
from monet_gui.ui.scientific_palette import ZERO_SPREAD_NOTE


def _attribute_text(value):
    if isinstance(value, Mapping):
        return ", ".join(f"{key}: {_attribute_text(item)}" for key, item in value.items())
    if isinstance(value, tuple):
        return ", ".join(_attribute_text(item) for item in value)
    return str(value)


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
        self.setMinimumWidth(120)
        layout = QVBoxLayout(self)
        title = QLabel("Network Inspector", self)
        layout.addWidget(title)
        self.minimize_button = QToolButton(self)
        self.minimize_button.setText("↘ Minimize Inspector")
        self.minimize_button.setToolTip("Return to the floating Inspector control.")
        self.minimize_button.clicked.connect(self.minimize_requested)
        layout.addWidget(self.minimize_button)
        self.selection_header = QLabel(self)
        self.selection_header.setTextFormat(Qt.TextFormat.PlainText)
        self.selection_header.setWordWrap(True)
        self.selection_header.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.selection_header)
        self.details_button = QToolButton(self)
        self.details_button.setText("Topology Details")
        self.details_button.setCheckable(True)
        self.details_button.setChecked(True)
        self.details_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        layout.addWidget(self.details_button)
        self.details = QPlainTextEdit(self)
        self.details.setReadOnly(True)
        self.details.setAccessibleName("Selected topology information")
        layout.addWidget(self.details)
        self.details_button.toggled.connect(self._toggle_details)
        self._toggle_details(True)
        self.metric_message = QLabel(self)
        self.metric_message.setTextFormat(Qt.TextFormat.PlainText)
        self.metric_message.setWordWrap(True)
        layout.addWidget(self.metric_message)
        self.period_label = QLabel(self)
        self.period_label.setWordWrap(True)
        layout.addWidget(self.period_label)
        self.spread_summary = QLabel(self)
        self.spread_summary.setTextFormat(Qt.TextFormat.PlainText)
        self.spread_summary.setWordWrap(True)
        self.spread_summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.spread_summary)
        self.metric_table = QTableWidget(self)
        self.metric_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.metric_table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.metric_table.setWordWrap(True)
        self.metric_table.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.metric_table.verticalHeader().hide()
        self.metric_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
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
        self.layout().setStretchFactor(self.details, 1 if full_details else 0)
        if selection is None:
            self.selection_header.clear()
            text = "Select a node or link to inspect its topology information."
        elif selection[0] == "node":
            node = self.topology.nodes[selection[1]]
            self.selection_header.setText(f"{node.label} — Node ID: {node.id}\n"
                                          f"Latitude: {node.latitude} · Longitude: {node.longitude}")
            connected = sum(node.id in (link.source_id, link.destination_id)
                            for link in self.topology.links.values())
            lines = [node.label, f"Node ID: {node.id}",
                     f"Latitude: {node.latitude}", f"Longitude: {node.longitude}",
                     f"Connected directional links: {connected}"]
            for key, value in node.attributes.items():
                if key not in ("id", "label", "latitude", "longitude"):
                    lines.append(f"{key}: {_attribute_text(value)}")
            text = "\n".join(lines)
        elif selection[0] == "link":
            link = self.topology.links[selection[1]]
            connection = next(group for group in self.topology.physical_connections
                              if link.id in group.directed_link_ids)
            direction = f"{self._node_name(link.source_id)} → {self._node_name(link.destination_id)}"
            self.selection_header.setText(f"Directed link ID: {link.id}\n{direction}\n"
                                          f"Reported length: {link.length_km} km")
            lines = [f"Link ID: {link.id}", direction, f"Reported length: {link.length_km} km"]
            for key, value in link.attributes.items():
                if key not in ("id", "src", "dst", "length"):
                    lines.append(f"{key}: {_attribute_text(value)}")
            lines.extend(["", f"Endpoint group: {connection.node_ids}",
                          "Group directional link IDs: " + ", ".join(map(str, connection.directed_link_ids)),
                          "An endpoint group does not necessarily represent one physical cable."])
            text = "\n".join(lines)
        else:
            connection = next(connection for connection in self.topology.physical_connections
                              if connection.node_ids == selection[1])
            self.selection_header.setText(
                "Endpoint group: " + " — ".join(self._node_name(node_id) for node_id in connection.node_ids)
                + "\nDirectional link IDs: " + ", ".join(str(link_id) for link_id in connection.directed_link_ids)
                + "\nLengths (km): " + "; ".join(
                    f"{link_id}: {self.topology.links[link_id].length_km}"
                    for link_id in connection.directed_link_ids)
            )
            lines = ["Endpoint group", *(self._node_name(node_id) for node_id in connection.node_ids),
                     "", "Directional records are listed separately.",
                     "An endpoint group does not necessarily represent one physical cable."]
            for link_id in connection.directed_link_ids:
                link = self.topology.links[link_id]
                lines.extend(["", f"Link ID: {link.id}",
                              f"{self._node_name(link.source_id)} → {self._node_name(link.destination_id)}",
                              f"Reported length: {link.length_km} km"])
                for key, value in link.attributes.items():
                    if key not in ("id", "src", "dst", "length"):
                        lines.append(f"{key}: {_attribute_text(value)}")
            text = "\n".join(lines)
        self.details.setPlainText(text)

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
        if kind == "node":
            rows = [(identifier, metric, metric) for metric in NODE_METRICS]
        else:
            link_ids = ((identifier,) if kind == "link" else
                        next(group.directed_link_ids for group in self.topology.physical_connections
                             if group.node_ids == identifier))
            rows = []
            for link_id in link_ids:
                link = self.topology.links[link_id]
                direction = f"Link {link_id}: {link.source_id} → {link.destination_id}"
                for metric in LINK_METRICS:
                    unit = " (%)" if metric.endswith("_pct") else ""
                    rows.append((link_id, metric, f"{direction}\n{metric}{unit}"))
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
                header.setBackground(color)
                header.setForeground(QColor("black" if color.lightness() > 128 else "white"))
                swatch = QPixmap(12, 12)
                swatch.fill(color)
                header.setIcon(QIcon(swatch))
            self.metric_table.setHorizontalHeaderItem(column, header)
            self.metric_table.setColumnWidth(column, 120)
            records = data.nodes if kind == "node" else data.links
            for row_number, (record_id, metric, label) in enumerate(rows):
                record = records.get((result.period, record_id))
                value = data.raw_cell("nodes" if kind == "node" else "links", result.period, record_id, metric) if record is not None else "Missing record"
                item = QTableWidgetItem(value if value != "" else "(empty cell)")
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                item.setToolTip(f"{metric}: {value!r}" if record is not None else
                                f"No {kind} record for ID {record_id} at period {result.period}.")
                self.metric_table.setItem(row_number, column, item)
        if comparing:
            column = 1 + len(result.runs)
            header = QTableWidgetItem("Δ\nTarget − Baseline")
            header.setToolTip("Δ = Target − Baseline. Percentage differences are in percentage points (pp).")
            self.metric_table.setHorizontalHeaderItem(column, header)
            self.metric_table.setColumnWidth(column, 150)
            baseline, target = (data.nodes if kind == "node" else data.links for _, data in result.runs)
            for row_number, (record_id, metric, _) in enumerate(rows):
                base = baseline.get((result.period, record_id))
                other = target.get((result.period, record_id))
                text = difference_text(metric, base[metric] if base is not None else None,
                                       other[metric] if other is not None else None)
                item = QTableWidgetItem(text)
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                item.setToolTip(text)
                self.metric_table.setItem(row_number, column, item)
        for row_number, (_, _, label) in enumerate(rows):
            item = QTableWidgetItem(label)
            item.setToolTip(label)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.metric_table.setItem(row_number, 0, item)
            if kind != "node":
                # Some native table delegates elide text after a newline. Use a
                # plain label so both the direction and metric are always shown.
                caption = QLabel(label, self.metric_table)
                caption.setTextFormat(Qt.TextFormat.PlainText)
                caption.setWordWrap(True)
                caption.setMargin(3)
                caption.setToolTip(label)
                self.metric_table.setCellWidget(row_number, 0, caption)
        self.metric_table.setColumnWidth(0, 160 if kind == "node" else 200)
        self.metric_table.show()
        self.metric_table.resizeRowsToContents()
        if kind != "node":
            for row_number in range(len(rows)):
                caption = self.metric_table.cellWidget(row_number, 0)
                self.metric_table.setRowHeight(row_number, max(
                    self.metric_table.rowHeight(row_number), caption.heightForWidth(200)))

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
