"""Four report-backed demand capacity plots sharing one small Qt panel."""

from dataclasses import dataclass, replace
from decimal import Decimal

from monet_gui.ui.scientific_rendering import AdaptiveBar, axis_float, capacity_segments, capacity_axes, link_boxes, style_link_box
from monet_gui.plot_presentation_config import resolve_presentation
from monet_gui.ui.scientific_rendering import apply_presentation, demand_difference_background
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

from monet_gui.application.active_runs import ActiveRuns
from monet_gui.application.demand_data import DemandResults, DemandRunSummary
from monet_gui.application.result_reader import ResultReadError
from monet_gui.ui.plot_refresh import excluded_details, labelled_notes
from monet_gui.ui.plot_common import PlotNavigationToolbar, PlotStatus, run_legend_labels, run_display_labels, inspection_identity
from monet_gui.ui.plot_presentation import ResponsivePlotCanvas, live_plot_figure
from monet_gui.ui.box_inspection import box_summary_hit, rendered_box_summary, statistical_details


PLOT_KINDS = (
    "demand_capacity_tbps", "demand_capacity_percent",
    "demand_difference_gbps", "demand_difference_percent",
)


@dataclass(frozen=True)
class _PreparedRun:
    summary: DemandRunSummary
    label: str
    values: tuple[Decimal, ...]
    omitted_values: int = 0


class DemandPlotPanel(QWidget):
    """Render one of four verified demand definitions; calculations live in DemandResults."""

    def __init__(self, kind: str, active_runs: ActiveRuns, data: DemandResults, parent=None, *, presentation=None):
        if kind not in PLOT_KINDS:
            raise ValueError(f"Unsupported demand plot: {kind}")
        super().__init__(parent)
        self.kind = kind
        self.active_runs = active_runs
        self.data = data
        self.presentation = presentation or resolve_presentation(kind)
        self._rendered_selection = None
        self._displayed_directories = ()
        self._box_artists = None
        self._box_inspection_appearances = {}
        self._bar_artists = {}
        self._run_outlines = {}
        self._zero_markers = {}
        self._hover_bars = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 8)
        self.figure = live_plot_figure(figsize=(8, 5))
        self.canvas = ResponsivePlotCanvas(self.figure)
        self.toolbar = PlotNavigationToolbar(self.canvas, self)
        if not self._is_stacked:
            self.canvas.mpl_connect("resize_event", self.canvas.clear_hover_tooltip)
            for mode in ("pan", "zoom"):
                self.toolbar._actions[mode].toggled.connect(self.canvas.clear_hover_tooltip)
        self.status_label = PlotStatus(self)
        self.canvas.presentation.status = self.status_label
        self.message_label = QLabel(self)
        self.message_label.setTextFormat(Qt.TextFormat.PlainText)
        self.message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message_label.setWordWrap(True)
        self.message_label.setStyleSheet("color: #40566a;")
        layout.addWidget(self.toolbar)
        layout.addWidget(self.canvas, 1)
        layout.addWidget(self.message_label, 1)
        layout.addWidget(self.status_label)
        self.canvas.mpl_connect("motion_notify_event", self._on_hover)

    @property
    def _is_stacked(self):
        return self.kind in ("demand_capacity_tbps", "demand_capacity_percent")

    def refresh(self):
        self.canvas.clear_hover_tooltip()
        self._selection = None
        self._prepared = ()
        self._omitted_notes = []
        self._rejected_notes = []
        if not self.active_runs.runs:
            self._show_message("No simulations loaded. Add a saved run in Active Simulations.")
            return
        if not self.active_runs.visible_runs:
            self._show_message("All simulations are hidden. Show a run in Active Simulations.")
            return
        selection = self.data.select(self.active_runs.visible_runs)
        self._selection = selection
        self._zero_required_counts = ({summary.run.directory: summary.zero_required_count
                                       for summary in selection.runs}
                                      if self.kind == "demand_difference_percent" else {})
        self._cache_rejected_details(selection.runs)
        excluded = [f"{self.active_runs.appearance(run).display_name} ({run.run_id}): {reason}"
                    for run, reason in selection.excluded]
        if selection.message:
            self._show_message(selection.message,
                               excluded + self._rejected_details())
            return
        labels = run_legend_labels(selection.runs, self.active_runs)
        prepared, omitted = self._prepare(selection.runs, labels)
        self._prepared = prepared
        if not prepared:
            explanation = f" {omitted[0]}" if omitted else ""
            self._show_message("No run has enough valid directional-demand data for this plot."
                               + explanation,
                               excluded + omitted + self._rejected_details())
            return
        directories = tuple(item.summary.run.directory for item in prepared)
        if selection == self._rendered_selection and directories == self._displayed_directories:
            self._update_appearance(prepared, set_ticks=False)
            self._update_status(selection, prepared, omitted, excluded)
            self.canvas.draw_idle()
            return

        self.figure.clear()
        self.toolbar.update()
        self._hover_bars = []
        self._bar_artists = {}
        self._run_outlines = {}
        self._zero_markers = {}
        self._box_artists = None
        self.message_label.hide()
        self.canvas.show()
        self.toolbar.update_visibility()
        axes = self.figure.add_subplot(111)
        if self._is_stacked:
            self._draw_stacked(axes, prepared, selection.period)
        else:
            self._draw_box(axes, prepared, selection.period)
        self._rendered_selection = selection
        self._displayed_directories = directories
        self._update_appearance(prepared, set_ticks=True)
        self._update_status(selection, prepared, omitted, excluded)
        self.canvas.draw_idle()

    def refresh_appearance(self):
        self.canvas.clear_hover_tooltip()
        selection = self._selection
        if selection is None:
            return
        excluded = excluded_details(selection, self.active_runs)
        labels = {summary.run.directory: label for summary, label in
                  zip(selection.runs, run_legend_labels(selection.runs, self.active_runs), strict=True)}
        omitted = labelled_notes(self._omitted_notes, labels)
        if self._rendered_selection is None:
            if selection.message:
                reasons = excluded + self._rejected_details()
            else:
                explanation = f" {omitted[0]}" if omitted else ""
                self.message_label.setText("No run has enough valid directional-demand data for this plot."
                                           + explanation)
                reasons = excluded + omitted + self._rejected_details()
            self.status_label.setText("; ".join(reasons), warning=bool(reasons))
            return
        self._prepared = tuple(replace(item, label=labels[item.summary.run.directory])
                               for item in self._prepared)
        self._update_appearance(self._prepared, set_ticks=False)
        self._update_status(selection, self._prepared, omitted, excluded)
        self.canvas.draw_idle()

    def _prepare(self, runs, labels):
        prepared = []
        omitted = []
        def omit(summary, label, reason):
            self._omitted_notes.append((summary.run, reason))
            omitted.append(f"{label}: {reason}")
        for summary, label in zip(runs, labels, strict=True):
            if not summary.observations:
                omit(summary, label, "no valid directional demands")
                continue
            try:
                if self.kind == "demand_capacity_tbps":
                    values = (summary.total_satisfied_tbps, summary.total_underprovisioned_tbps)
                    invalid_count = 0
                elif self.kind == "demand_capacity_percent":
                    values = summary.capacity_percentages
                    if values is None:
                        omit(summary, label, "total required capacity is zero; percentage undefined")
                        continue
                    invalid_count = 0
                else:
                    source = (summary.differences_gbps if self.kind == "demand_difference_gbps"
                              else summary.differences_percent)
                    values = tuple(value for value in source if axis_float(value) is not None)
                    invalid_count = len(source) - len(values)
                    if len(values) < 2:
                        omit(summary, label, f"{len(values)} plottable demand(s); at least 2 needed")
                        continue
            except ResultReadError as error:
                omit(summary, label, str(error))
                continue
            if any(axis_float(value) is None for value in values):
                omit(summary, label, "capacity cannot be represented on the plotting axis")
                continue
            prepared.append(_PreparedRun(summary, label, values, invalid_count))
        return tuple(prepared), omitted

    def _draw_stacked(self, axes, prepared, period):
        unit = "Tbps" if self.kind == "demand_capacity_tbps" else "%"
        for index, item in enumerate(prepared, start=1):
            satisfied, underprovisioned = item.values
            color = self.canvas.appearance.series_color(self.active_runs.appearance(item.summary.run).color)
            first, second = capacity_segments(axes, index, satisfied, underprovisioned,
                                               color, first_run=index == 1)
            directory = item.summary.run.directory
            self._bar_artists[directory] = (first, second)
            outline = AdaptiveBar(index, 0,
                                float(satisfied) + float(underprovisioned),
                                fill=False, edgecolor=color, linewidth=2.0, zorder=3, visible=False)
            axes.add_patch(outline)
            self._run_outlines[directory] = outline
            self._hover_bars.extend(((first, directory, "Satisfied requested", satisfied, unit),
                                     (second, directory, "Underprovisioned", underprovisioned, unit)))
            if satisfied == 0 and underprovisioned == 0:
                self._zero_markers[directory] = axes.scatter([index], [0], s=22, color=color, zorder=3)
        capacity_axes(axes, unit, len(prepared), self.presentation)

    def _draw_box(self, axes, prepared, period):
        data = [[float(value) for value in item.values] for item in prepared]
        self._box_artists = link_boxes(axes, data)
        self.canvas.presentation.set_box_legend(axes,self.presentation.legend_labels)
        if self.kind == "demand_difference_percent":
            self.canvas.presentation.set_percent_caption(axes,self.presentation.percentage_text)
        demand_difference_background(axes)
        axes.grid(axis="y", color="#dce4eb", linewidth=0.7)
        axes.set_axisbelow(True)

    def _update_appearance(self, prepared, *, set_ticks):
        if not self._is_stacked:
            self._box_inspection_appearances = {
                item.summary.run.directory: self.active_runs.appearance(item.summary.run) for item in prepared}
        axes = self.figure.axes[0]
        if not self._is_stacked:
            self.canvas.presentation.set_box_legend(axes,self.presentation.legend_labels)
            if self.kind=='demand_difference_percent':
                self.canvas.presentation.set_percent_caption(axes,self.presentation.percentage_text)
        apply_presentation(axes,self.presentation)
        labels = run_display_labels([item.summary for item in prepared], self.active_runs)
        colors = [self.canvas.appearance.series_color(self.active_runs.appearance(item.summary.run).color)
                  for item in prepared]
        for index, (item, color) in enumerate(zip(prepared, colors, strict=True)):
            directory = item.summary.run.directory
            if self._is_stacked:
                first, second = self._bar_artists[directory]
                first.set_facecolor(color)
                first.set_edgecolor(color)
                second.set_edgecolor(color)
                self._run_outlines[directory].set_edgecolor(color)
                if directory in self._zero_markers:
                    self._zero_markers[directory].set_color(color)
            else:
                style_link_box(self._box_artists, index, color)
        if set_ticks:
            axes.set_xticks(range(1, len(prepared) + 1), labels)
        self.canvas.presentation.set_ticks(axes, labels, colors)

    def _update_status(self, selection, prepared, omitted, excluded):
        note = f"Period {selection.period} · all reported directional demands; directions are not merged. "
        if self._is_stacked:
            note += ("Solid simulation color = satisfied requested; transparent same-color hatching = underprovisioned. "
                     "Thin outlines bound underprovisioned segments; run colors label simulations. ")
        else:
            note += ("Difference = allocated − required; the dashed zero line marks exact provisioning. "
                     "Shading identifies provisioning states. Overprovisioning is not necessarily better. "
                     "Whiskers extend to the most extreme values within 1.5 × IQR; points beyond are outliers. ")
        if self.kind == "demand_difference_percent":
            note += "Percentage difference = 100 × (allocated − required) / required, per directional demand. "
            note += "Zero-required demands have undefined percentages and are omitted. "
        counts = []
        for item in prepared:
            count = len(item.summary.observations) if self._is_stacked else len(item.values)
            label = f"{item.label}: n={count}"
            if self.kind == "demand_difference_percent":
                zero_required = self._zero_required_counts[item.summary.run.directory]
                if zero_required:
                    label += f" ({zero_required} zero-required omitted)"
            if item.omitted_values:
                label += f" ({item.omitted_values} unplottable omitted)"
            counts.append(label)
        note += "; ".join(counts) + "."
        rejected = self._rejected_details()
        if omitted:
            note += " Omitted: " + "; ".join(omitted) + "."
        if rejected:
            note += " Invalid rows: " + "; ".join(rejected) + "."
        if excluded:
            note += " Excluded runs: " + "; ".join(excluded)
        if not self._is_stacked:
            unit = self.presentation.unit
            note += "\n" + statistical_details(
                self._box_artists, [item.label for item in prepared],
                metric="allocated − required", unit=unit, entities="directional demands")
        warning = bool(omitted or rejected or excluded or any(
            item.omitted_values or (self.kind == "demand_difference_percent"
                                     and self._zero_required_counts[item.summary.run.directory]) for item in prepared))
        self.status_label.setText(note + ("\n" + self.presentation.details_text if self.presentation.details_text else ""),
                                  warning=warning)

    def _cache_rejected_details(self, runs):
        for summary in runs:
            if summary.rejected:
                grouped = {}
                for rejected in summary.rejected:
                    grouped.setdefault(rejected.reason, []).append(rejected.demand_id)
                reasons = []
                for reason, identifiers in grouped.items():
                    examples = ", ".join(f"demand {identifier}" for identifier in identifiers[:5])
                    if len(identifiers) > 5:
                        examples += f", and {len(identifiers) - 5} more"
                    reasons.append(f"{reason} ({examples})")
                self._rejected_notes.append((summary.run,
                                             f"{len(summary.rejected)} rejected; " + "; ".join(reasons)))

    def _rejected_details(self):
        return [f"{self.active_runs.appearance(run).display_name} ({run.run_id}): {reason}"
                for run, reason in self._rejected_notes]

    def _show_message(self, message, reasons=()):
        self.canvas.clear_hover_tooltip()
        self.canvas.presentation.clear()
        self.figure.clear()
        self.toolbar.update()
        self._rendered_selection = None
        self._displayed_directories = ()
        self._box_artists = None
        self._box_inspection_appearances = {}
        self._bar_artists = {}
        self._run_outlines = {}
        self._zero_markers = {}
        self._hover_bars = []
        self.canvas.hide()
        self.toolbar.hide()
        self.message_label.setText(message)
        self.message_label.show()
        self.status_label.setText("; ".join(reasons), warning=bool(reasons))

    def _on_hover(self, event):
        if not self._is_stacked:
            self._on_box_hover(event)
            return
        if (event.inaxes not in self.figure.axes or not self._is_stacked
                or not self.canvas.isVisible() or self.toolbar.mode):
            self.canvas.clear_hover_tooltip()
            return
        visible = {run.directory: run for run in self.active_runs.visible_runs}
        # Bind to the run that produced the retained artist, not a replacement
        # object at the same directory while the coordinator update is pending.
        eligible = [(item, tick) for item, tick in
                    zip(self._prepared, self.figure.axes[0].get_xticklabels())
                    if visible.get(item.summary.run.directory) is item.summary.run]
        labels = run_legend_labels(tuple(item.summary for item, _ in eligible), self.active_runs)
        identities = {
            item.summary.run.directory: (item.summary.run,
                inspection_identity(tick, label) if label == item.label else label)
            for (item, tick), label in zip(eligible, labels, strict=True)}
        for patch, directory, category, value, _ in self._hover_bars:
            binding = identities.get(directory)
            if binding is not None and patch.get_visible() and patch.contains(event)[0]:
                run, identity = binding
                if identity == run.run_id:
                    identity = f"{identity} · {run.run_id}"  # Preserve ordinary stacked tooltip text.
                self.canvas.set_hover_tooltip(self.presentation.tooltip_text + ("\n" if self.presentation.tooltip_text else "") +
                                            f"{identity}\n{self.presentation.legend_labels[0 if category == 'Satisfied requested' else 1]}: {value} {self.presentation.unit}")
                return
        self.canvas.clear_hover_tooltip()

    def _on_box_hover(self, event):
        if (self._rendered_selection is None or self._box_artists is None
                or not self.canvas.isVisible() or self.toolbar.mode or not self.figure.axes
                or event.inaxes is not self.figure.axes[0] or event.xdata is None or event.ydata is None):
            self.canvas.clear_hover_tooltip()
            return
        current = {run.directory: run for run in self.active_runs.visible_runs}
        for index, (item, tick) in enumerate(zip(self._prepared, event.inaxes.get_xticklabels())):
            run = item.summary.run
            if (current.get(run.directory) is not run
                    or self.active_runs.appearance(run) != self._box_inspection_appearances[run.directory]):
                continue
            summary = rendered_box_summary(self._box_artists, index)
            if summary is not None and box_summary_hit(self._box_artists, index, event):
                unit = self.presentation.unit
                identity = inspection_identity(tick, item.label)
                self.canvas.set_hover_tooltip(
                    self.presentation.tooltip_text + ("\n" if self.presentation.tooltip_text else "") +
                    f"Simulation: {identity}\nAllocated − required ({unit}) · n = {len(item.values)}"
                    f" · period {self._rendered_selection.period}\nRendered (≈6 significant digits):\n"
                    + "\n".join(summary.lines(unit)))
                return
        self.canvas.clear_hover_tooltip()
