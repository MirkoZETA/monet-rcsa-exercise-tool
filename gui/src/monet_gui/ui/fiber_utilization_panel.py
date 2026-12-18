"""Box distributions of reported per-fiber utilization by simulation."""

from monet_gui.ui.scientific_rendering import axis_float, link_boxes, style_link_box
from monet_gui.plot_presentation_config import resolve_presentation
from monet_gui.ui.scientific_rendering import apply_presentation
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

from monet_gui.application.active_runs import ActiveRuns
from monet_gui.application.fiber_data import FiberResults
from monet_gui.ui.plot_refresh import excluded_details, labelled_notes
from monet_gui.ui.plot_common import PlotNavigationToolbar, PlotStatus, run_legend_labels, run_display_labels, inspection_identity
from monet_gui.ui.plot_presentation import ResponsivePlotCanvas, live_plot_figure
from monet_gui.ui.box_inspection import box_summary_hit, rendered_box_summary, statistical_details


class FiberUtilizationPanel(QWidget):
    def __init__(self, active_runs: ActiveRuns, data: FiberResults, parent=None, *, presentation=None):
        super().__init__(parent)
        self.active_runs = active_runs
        self.data = data
        self.presentation = presentation or resolve_presentation('fiber_utilization_box')
        self.box_artists = None
        self._rendered_selection = None
        self._included = ()
        self._inspection_appearances = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 8)
        self.figure = live_plot_figure(figsize=(8, 5))
        self.canvas = ResponsivePlotCanvas(self.figure)
        self.toolbar = PlotNavigationToolbar(self.canvas, self)
        self.canvas.mpl_connect("motion_notify_event", self._on_hover)
        self.canvas.mpl_connect("resize_event", self.canvas.clear_hover_tooltip)
        for mode in ("pan", "zoom"):
            self.toolbar._actions[mode].toggled.connect(self.canvas.clear_hover_tooltip)
        self.message_label = QLabel(self)
        self.message_label.setTextFormat(Qt.TextFormat.PlainText)
        self.message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message_label.setWordWrap(True)
        self.message_label.setStyleSheet("color: #40566a;")
        self.status_label = PlotStatus(self)
        self.canvas.presentation.status = self.status_label
        layout.addWidget(self.toolbar)
        layout.addWidget(self.canvas, 1)
        layout.addWidget(self.message_label, 1)
        layout.addWidget(self.status_label)

    def refresh(self):
        self.canvas.clear_hover_tooltip()
        self._selection = None
        self._omitted_notes = []
        if not self.active_runs.runs:
            self._show_message("No simulations loaded. Add a saved run in Active Simulations.")
            return
        if not self.active_runs.visible_runs:
            self._show_message("All simulations are hidden. Show a run in Active Simulations.")
            return
        selection = self.data.select(self.active_runs.visible_runs)
        self._selection = selection
        self._missing_counts = {summary.run.directory: summary.missing_count for summary in selection.runs}
        excluded = [f"{self.active_runs.appearance(run).display_name} ({run.run_id}): {reason}"
                    for run, reason in selection.excluded]
        if selection.message:
            self._show_message(selection.message, excluded)
            return
        labels = run_legend_labels(selection.runs, self.active_runs)
        included = []
        omitted = []
        for summary, label in zip(selection.runs, labels, strict=True):
            values = [number for value in summary.values if (number := axis_float(value)) is not None]
            unplottable = len(summary.values) - len(values)
            if len(values) < 2:
                reason = (f"{len(values)} plottable fiber(s); at least 2 needed"
                          + (f", {summary.missing_count} missing/invalid" if summary.missing_count else ""))
                self._omitted_notes.append((summary.run, reason))
                omitted.append(f"{label}: {reason}")
                continue
            included.append((summary, label, tuple(values), unplottable))
        included = tuple(included)
        if not included:
            self._show_message("No run has at least two valid fiber utilization values.",
                               omitted + excluded)
            return
        if selection == self._rendered_selection and self.box_artists is not None:
            self._included = included
            self._update_appearance(included)
            self._set_status(selection, included, omitted, excluded)
            self.canvas.draw_idle()
            return
        self.figure.clear()
        self.toolbar.update()
        self.message_label.hide()
        self.canvas.show()
        self.toolbar.update_visibility()
        axes = self.figure.add_subplot(111)
        self.box_artists = link_boxes(axes, [values for _, _, values, _ in included])
        self.canvas.presentation.set_box_legend(axes, self.presentation.legend_labels)
        self.canvas.presentation.set_population_caption(axes, 'fiber_utilization_box', self.presentation.population_text)
        axes.set_xlim(0.45, len(included) + 0.55)
        axes.set_xticks(range(1, len(included) + 1))
        axes.grid(axis="y", color="#dce4eb", linewidth=0.7)
        axes.set_axisbelow(True)
        self._rendered_selection = selection
        self._included = included
        self._update_appearance(included)
        self._set_status(selection, included, omitted, excluded)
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
        if self.box_artists is None:
            self.status_label.setText("; ".join(omitted + excluded), warning=bool(omitted + excluded))
            return
        self._included = tuple((summary, labels[summary.run.directory], values, unplottable)
                               for summary, _, values, unplottable in self._included)
        self._update_appearance(self._included)
        self._set_status(selection, self._included, omitted, excluded)
        self.canvas.draw_idle()

    def _update_appearance(self, included):
        self._inspection_appearances = {summary.run.directory: self.active_runs.appearance(summary.run)
                                        for summary, _, _, _ in included}
        axes = self.figure.axes[0]
        self.canvas.presentation.set_box_legend(axes,self.presentation.legend_labels)
        self.canvas.presentation.set_population_caption(axes,'fiber_utilization_box',self.presentation.population_text)
        apply_presentation(axes,self.presentation)
        summaries = [summary for summary, _, _, _ in included]
        colors = [self.canvas.appearance.series_color(self.active_runs.appearance(summary.run).color)
                  for summary in summaries]
        for index, color in enumerate(colors):
            style_link_box(self.box_artists, index, color)
        self.canvas.presentation.set_ticks(axes, run_display_labels(summaries, self.active_runs), colors)

    def _set_status(self, selection, included, omitted, excluded):
        details = []
        for summary, label, values, unplottable in included:
            note = f"{label}: n={len(values)}"
            missing_count = self._missing_counts[summary.run.directory]
            if missing_count:
                note += f", {missing_count} missing/invalid"
            if unplottable:
                note += f", {unplottable} axis-unplottable"
            details.append(note)
        note = (f"Period {selection.period} · one reported observation per "
                "(directional link, fiber index); no link or direction aggregation. "
                "Median, Q1, Q3; whiskers reach observed values within 1.5 × IQR; "
                "points beyond are outliers. " + "; ".join(details) + ".")
        if omitted:
            note += " Omitted runs: " + "; ".join(omitted) + "."
        if excluded:
            note += " Excluded runs: " + "; ".join(excluded)
        note += "\n" + statistical_details(self.box_artists, [label for _, label, _, _ in included],
                                            unit=self.presentation.unit)
        warning = bool(omitted or excluded or any(
            self._missing_counts[summary.run.directory] or unplottable for summary, _, _, unplottable in included))
        self.status_label.setText(note + ("\n" + self.presentation.details_text if self.presentation.details_text else ""),
                                  warning=warning)

    def _on_hover(self, event):
        if (self._rendered_selection is None or self.box_artists is None
                or not self.canvas.isVisible() or self.toolbar.mode or not self.figure.axes
                or event.inaxes is not self.figure.axes[0] or event.xdata is None or event.ydata is None):
            self.canvas.clear_hover_tooltip()
            return
        current = {run.directory: run for run in self.active_runs.visible_runs}
        for index, ((summary, _, values, _), tick) in enumerate(zip(self._included, event.inaxes.get_xticklabels())):
            run = summary.run
            if (current.get(run.directory) is not run
                    or self.active_runs.appearance(run) != self._inspection_appearances[run.directory]):
                continue
            statistics = rendered_box_summary(self.box_artists, index)
            if statistics is not None and box_summary_hit(self.box_artists, index, event):
                identity = inspection_identity(tick, self._included[index][1])
                self.canvas.set_hover_tooltip(
                    self.presentation.tooltip_text + ("\n" if self.presentation.tooltip_text else "") +
                    f"Simulation: {identity}\nFiber utilization ({self.presentation.unit}) · n = {len(values)}"
                    f" · period {self._rendered_selection.period}\nRendered (≈6 significant digits):\n"
                    + "\n".join(statistics.lines(self.presentation.unit)))
                return
        self.canvas.clear_hover_tooltip()

    def _show_message(self, message, details=()):
        self.canvas.clear_hover_tooltip()
        self.canvas.presentation.clear()
        self.figure.clear()
        self.toolbar.update()
        self.box_artists = None
        self._rendered_selection = None
        self._included = ()
        self._inspection_appearances = {}
        self.canvas.hide()
        self.toolbar.hide()
        self.message_label.setText(message)
        self.message_label.show()
        self.status_label.setText("; ".join(details), warning=bool(details))
