"""Box distributions of reported directional-link utilization by simulation."""

from monet_gui.ui.scientific_rendering import link_boxes, style_link_box
from monet_gui.plot_presentation_config import resolve_presentation
from monet_gui.ui.scientific_rendering import apply_presentation
from matplotlib.figure import Figure
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

from monet_gui.application.active_runs import ActiveRuns
from monet_gui.application.plot_data import LinkUtilizationData
from monet_gui.ui.plot_refresh import excluded_details
from monet_gui.ui.plot_common import PlotNavigationToolbar, PlotStatus, run_legend_labels, run_display_labels, inspection_identity
from monet_gui.ui.plot_presentation import ResponsivePlotCanvas
from monet_gui.ui.box_inspection import box_summary_hit, rendered_box_summary, statistical_details


class LinkUtilizationBoxPanel(QWidget):
    """One Matplotlib box per run with at least two valid directional links."""

    def __init__(self, active_runs: ActiveRuns, data: LinkUtilizationData, parent=None, *, presentation=None):
        super().__init__(parent)
        self.active_runs = active_runs
        self.data = data
        self.presentation = presentation or resolve_presentation('link_utilization_box')
        self.box_artists = None
        self._rendered_result = None
        self._inspection_runs = ()
        self._inspection_appearances = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 8)
        self.figure = Figure(figsize=(8, 5), layout="constrained")
        self.canvas = ResponsivePlotCanvas(self.figure)
        self.toolbar = PlotNavigationToolbar(self.canvas, self)
        self.canvas.mpl_connect("motion_notify_event", self._on_hover)
        self.canvas.mpl_connect("resize_event", self.canvas.clear_hover_tooltip)
        for mode in ("pan", "zoom"):
            self.toolbar._actions[mode].toggled.connect(self.canvas.clear_hover_tooltip)
        self.status_label = PlotStatus(self)
        self.canvas.presentation.status = self.status_label
        self.message_label = QLabel(self)
        self.message_label.setTextFormat(Qt.TextFormat.PlainText)
        self.message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message_label.setWordWrap(True)
        self.message_label.setStyleSheet("color: #40566a; font-size: 14px;")
        layout.addWidget(self.toolbar)
        layout.addWidget(self.canvas, 1)
        layout.addWidget(self.message_label, 1)
        layout.addWidget(self.status_label)

    def refresh(self):
        self.canvas.clear_hover_tooltip()
        self._selection = None
        if not self.active_runs.runs:
            self._show_message("No simulations loaded. Add a saved run in Active Simulations.")
            return
        if not self.active_runs.visible_runs:
            self._show_message("All simulations are hidden. Show a run in Active Simulations.")
            return
        result = self.data.select(self.active_runs.visible_runs)
        self._selection = result
        self._observation_counts = {series.run.directory: len(series.observations)
                                    for series in result.series}
        excluded = [f"{self.active_runs.appearance(run).display_name} ({run.run_id}): {reason}"
                    for run, reason in result.excluded]
        if result.message:
            self._show_message(result.message, excluded)
            return

        labels = run_legend_labels(result.series, self.active_runs)
        included = [(series, label) for series, label in zip(result.series, labels, strict=True)
                    if len(series.observations) >= 2]
        omitted = [f"{label}: {len(series.observations)} valid link(s); at least 2 needed"
                   for series, label in zip(result.series, labels, strict=True)
                   if len(series.observations) < 2]
        if not included:
            self._show_message("No run has at least two valid directional-link utilization values.",
                               excluded + omitted)
            return

        if result == self._rendered_result and self.box_artists is not None:
            self._update_appearance(included, set_ticks=False)
            self._update_status(result, included, omitted, excluded)
            self.canvas.draw_idle()
            return

        self.figure.clear()
        self.toolbar.update()
        self.message_label.hide()
        self.canvas.show()
        self.toolbar.update_visibility()
        axes = self.figure.add_subplot(111)
        datasets = [[float(value) for value in series.observations] for series, _ in included]
        self.box_artists = link_boxes(axes, datasets)
        self._update_appearance(included, set_ticks=True)

        apply_presentation(axes, self.presentation)
        self.canvas.presentation.set_box_legend(axes, self.presentation.legend_labels)
        axes.set_ylim(bottom=0)
        axes.grid(axis="y", color="#dce4eb", linewidth=0.7)
        axes.set_axisbelow(True)
        apply_presentation(axes, self.presentation)
        self._rendered_result = result
        self._update_status(result, included, omitted, excluded)
        self.canvas.draw_idle()

    def _update_appearance(self, included, *, set_ticks):
        self._inspection_runs = tuple(series.run for series, _ in included)
        self._inspection_appearances = {run.directory: self.active_runs.appearance(run)
                                        for run in self._inspection_runs}
        axes = self.figure.axes[0]
        self.canvas.presentation.set_box_legend(axes,self.presentation.legend_labels)
        apply_presentation(axes,self.presentation)
        for index, (series, _) in enumerate(included):
            color = self.canvas.appearance.series_color(self.active_runs.appearance(series.run).color)
            style_link_box(self.box_artists, index, color)
        labels = run_display_labels([series for series, _ in included], self.active_runs)
        if set_ticks:
            axes.set_xticks(range(1, len(included) + 1), labels)
        self.canvas.presentation.set_ticks(axes, labels)
        for tick, (series, _) in zip(axes.get_xticklabels(), included, strict=True):
            tick.set_color(self.canvas.appearance.series_color(self.active_runs.appearance(series.run).color))

    def _update_status(self, result, included, omitted, excluded):
        counts = [f"{label}: n={self._observation_counts[series.run.directory]}"
                  for series, label in included]
        note = (f"Period {result.period} · one observation per directional link. "
                "Whiskers extend to the most extreme values within 1.5 × IQR; points beyond are outliers. "
                + "; ".join(counts) + ".")
        if omitted:
            note += " Omitted: " + "; ".join(omitted) + "."
        if excluded:
            note += " Excluded: " + "; ".join(excluded)
        note += "\n" + statistical_details(self.box_artists, [label for _, label in included],
                                            unit=self.presentation.unit)
        self.status_label.setText(note + ("\n" + self.presentation.details_text if self.presentation.details_text else ""))

    def refresh_appearance(self):
        self.canvas.clear_hover_tooltip()
        result = self._selection
        if result is None:
            return
        excluded = excluded_details(result, self.active_runs)
        if result.message:
            self.status_label.setText("; ".join(excluded))
            return
        labels = run_legend_labels(result.series, self.active_runs)
        included, omitted = [], []
        for series, label in zip(result.series, labels, strict=True):
            count = self._observation_counts[series.run.directory]
            if count >= 2:
                included.append((series, label))
            else:
                omitted.append(f"{label}: {count} valid link(s); at least 2 needed")
        if self.box_artists is None:
            self.status_label.setText("; ".join(excluded + omitted))
            return
        self._update_appearance(included, set_ticks=False)
        apply_presentation(self.figure.axes[0], self.presentation)
        self._update_status(result, included, omitted, excluded)
        self.canvas.draw_idle()

    def _on_hover(self, event):
        if (self._rendered_result is None or self.box_artists is None
                or not self.canvas.isVisible() or self.toolbar.mode or not self.figure.axes
                or event.inaxes is not self.figure.axes[0] or event.xdata is None or event.ydata is None):
            self.canvas.clear_hover_tooltip()
            return
        current = {run.directory: run for run in self.active_runs.visible_runs}
        for index, (run, tick) in enumerate(zip(self._inspection_runs, event.inaxes.get_xticklabels())):
            if (current.get(run.directory) is not run
                    or self.active_runs.appearance(run) != self._inspection_appearances[run.directory]):
                continue
            summary = rendered_box_summary(self.box_artists, index)
            if summary is not None and box_summary_hit(self.box_artists, index, event):
                identity = inspection_identity(tick, run_legend_labels(
                    [series for series in self._rendered_result.series
                     if series.run in self._inspection_runs], self.active_runs)[index])
                self.canvas.set_hover_tooltip(
                    self.presentation.tooltip_text + ("\n" if self.presentation.tooltip_text else "") +
                    f"Simulation: {identity}\nLink utilization ({self.presentation.unit}) · n = {self._observation_counts[run.directory]}"
                    f" · period {self._rendered_result.period}\nRendered (≈6 significant digits):\n"
                    + "\n".join(summary.lines(self.presentation.unit)))
                return
        self.canvas.clear_hover_tooltip()

    def _show_message(self, message, reasons=()):
        self.canvas.clear_hover_tooltip()
        self.canvas.presentation.clear()
        self.figure.clear()
        self.toolbar.update()
        self.box_artists = None
        self._rendered_result = None
        self._inspection_runs = ()
        self._inspection_appearances = {}
        self.canvas.hide()
        self.toolbar.hide()
        self.message_label.setText(message)
        self.message_label.show()
        self.status_label.setText("; ".join(reasons))
