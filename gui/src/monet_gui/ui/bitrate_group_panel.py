"""Stacked counts of provisioned working lightpaths by reported bitrate."""

from monet_gui.plot_presentation_config import resolve_presentation
from monet_gui.ui.scientific_rendering import apply_presentation
from matplotlib.figure import Figure
from matplotlib.patheffects import AbstractPathEffect
from matplotlib.text import Text
from matplotlib.transforms import Bbox
from matplotlib.patches import Rectangle, Patch
from matplotlib.ticker import MaxNLocator, StrMethodFormatter
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

from monet_gui.application.active_runs import ActiveRuns
from monet_gui.application.lightpath_data import BITRATE_BANDS, LightpathResults
from monet_gui.ui.plot_refresh import excluded_details
from monet_gui.ui.plot_common import PlotNavigationToolbar, PlotStatus, run_legend_labels, run_display_labels, inspection_identity
from monet_gui.ui.plot_presentation import ResponsivePlotCanvas


from monet_gui.ui.scientific_rendering import (
    CATEGORY_COLORS, _SegmentGap, _SegmentCount, _IntegerCountLocator,
    bitrate_segments, bitrate_axes, bitrate_total,
)


class BitrateGroupPanel(QWidget):
    def __init__(self, active_runs: ActiveRuns, data: LightpathResults, parent=None, *, presentation=None):
        super().__init__(parent)
        self.active_runs = active_runs
        self.data = data
        self.presentation = presentation or resolve_presentation('lightpath_bitrate_groups')
        self._rendered_selection = None
        self._outlines = {}
        self._zero_markers = {}
        self._bars = {}
        self._count_labels = []
        self._hover_appearances = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 8)
        self.figure = Figure(figsize=(8, 5), layout="constrained")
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
        self.message_label.setStyleSheet("color: #40566a; font-size: 14px;")
        self.status_label = PlotStatus(self)
        self.canvas.presentation.status = self.status_label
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
        selection = self.data.select(self.active_runs.visible_runs)
        self._selection = selection
        self._counts = {summary.run.directory: summary.bitrate_counts for summary in selection.runs}
        self._totals = {directory: counts.total for directory, counts in self._counts.items()}
        self._inactive_counts = {summary.run.directory: summary.inactive_count for summary in selection.runs}
        excluded = [f"{self.active_runs.appearance(run).display_name} ({run.run_id}): {reason}"
                    for run, reason in selection.excluded]
        if selection.message:
            self._show_message(selection.message, excluded)
            return
        labels = run_legend_labels(selection.runs, self.active_runs)
        if selection == self._rendered_selection and self.figure.axes:
            self._update_appearance(selection.runs, labels)
            self._set_status(selection, labels, excluded)
            self.canvas.draw_idle()
            return
        self.figure.clear()
        self.toolbar.update()
        self._outlines = {}
        self._zero_markers = {}
        self._bars = {}
        self._count_labels = []
        self.message_label.hide()
        self.canvas.show()
        self.toolbar.update_visibility()
        axes = self.figure.add_subplot(111)
        max_total = 0
        for index, summary in enumerate(selection.runs, start=1):
            counts = self._counts[summary.run.directory]
            bars, count_labels = bitrate_segments(axes, index, counts.categories)
            self._count_labels.extend(count_labels)
            self._bars[summary.run.directory] = bars
            outline = Rectangle((index - 0.31, 0), 0.62, counts.total,
                                fill=False, linewidth=2.0, zorder=3, visible=False)
            axes.add_patch(outline)
            self._outlines[summary.run.directory] = outline
            marker = bitrate_total(axes, index, counts.total)
            if marker is not None:
                self._zero_markers[summary.run.directory] = marker
            max_total = max(max_total, counts.total)
        bitrate_axes(axes, len(selection.runs), max_total, self.presentation)
        apply_presentation(axes, self.presentation)
        self.canvas.presentation.set_population_caption(axes, 'lightpath_bitrate_groups', self.presentation.population_text)
        self._rendered_selection = selection
        self._update_appearance(selection.runs, labels)
        self._set_status(selection, labels, excluded)
        self.canvas.draw_idle()

    def refresh_appearance(self):
        self.canvas.clear_hover_tooltip()
        selection = self._selection
        if selection is None:
            return
        excluded = excluded_details(selection, self.active_runs)
        if self._rendered_selection is None:
            self.status_label.setText("; ".join(excluded))
            return
        labels = run_legend_labels(selection.runs, self.active_runs)
        self._update_appearance(selection.runs, labels)
        apply_presentation(self.figure.axes[0], self.presentation)
        self._set_status(selection, labels, excluded)
        self.canvas.draw_idle()

    def _update_appearance(self, runs, labels):
        self._hover_appearances = {summary.run.directory: self.active_runs.appearance(summary.run)
                                   for summary in runs}
        axes = self.figure.axes[0]
        self.canvas.presentation.set_population_caption(axes,'lightpath_bitrate_groups',self.presentation.population_text)
        apply_presentation(axes,self.presentation)
        self.canvas.presentation.set_ticks(axes, run_display_labels(runs, self.active_runs))
        for tick, summary in zip(axes.get_xticklabels(), runs, strict=True):
            color = self.active_runs.appearance(summary.run).color
            tick.set_color(color)
            self._outlines[summary.run.directory].set_edgecolor(color)
            if summary.run.directory in self._zero_markers:
                self._zero_markers[summary.run.directory].set_color(color)

    def _on_hover(self, event):
        selection = self._rendered_selection
        if (selection is None or not self.canvas.isVisible() or self.toolbar.mode
                or not self.figure.axes or event.inaxes is not self.figure.axes[0]
                or event.xdata is None or event.ydata is None):
            self.canvas.clear_hover_tooltip()
            return
        current = {run.directory: run for run in self.active_runs.visible_runs}
        ticks = event.inaxes.get_xticklabels()
        for summary, tick in zip(selection.runs, ticks):
            directory = summary.run.directory
            # Suppress stale bindings before the coordinator's queued refresh,
            # including a replacement SavedRun at the same directory.
            if (current.get(directory) is not summary.run
                    or self.active_runs.appearance(summary.run) != self._hover_appearances[directory]):
                continue
            total = self._totals[directory]
            if not 0 < event.ydata < total:
                continue  # Outer outline, total annotation and zero marker.
            for index, bar in enumerate(self._bars[directory]):
                count = self._counts[directory].categories[index]
                if (count > 0 and bar.get_visible() and bar.get_height() > 0
                        and bar.get_x() < event.xdata < bar.get_x() + bar.get_width()
                        and bar.get_y() <= event.ydata <= bar.get_y() + bar.get_height()):
                    # Shared boundaries belong to the first positive band in
                    # existing band order. Only retained scientific rectangles
                    # participate; decorative axes patches are never searched.
                    _, lower, upper = BITRATE_BANDS[index]
                    closing = "]" if index == len(BITRATE_BANDS) - 1 else ")"
                    identity = inspection_identity(tick, run_legend_labels(
                        selection.runs, self.active_runs)[selection.runs.index(summary)])
                    self.canvas.set_hover_tooltip(
                        self.presentation.tooltip_text + ("\n" if self.presentation.tooltip_text else "") +
                        f"Simulation: {identity}\nBitrate: [{lower}, {upper}{closing} {self.presentation.unit}\n"
                        f"Working lightpaths: {count}\nCounted total: {total}\nPeriod: {selection.period}")
                    return
        self.canvas.clear_hover_tooltip()

    def _set_status(self, selection, labels, excluded):
        details = []
        for summary, label in zip(selection.runs, labels, strict=True):
            counts = self._counts[summary.run.directory]
            if (self.active_runs.appearance(summary.run).display_name == summary.run.run_id
                    and "[" not in label):
                label = summary.run.run_id
            bands = "/".join(str(count) for count in counts.categories)
            details.append(f"{label}: total {self._totals[summary.run.directory]}, bands {bands}, "
                           f"backup {summary.backup_count}, inactive {self._inactive_counts[summary.run.directory]}, "
                           f"{counts.out_of_range} out of range, {counts.invalid} invalid bitrate")
        note = (f"Period {selection.period} · provisioned working paths (inactive included; backup excluded). "
                f"Bands left to right: [100,200), [200,350), [350,500), [500,600] {self.presentation.unit}. "
                "Fixed light-to-dark blues encode increasing bitrate; run colors label simulations. "
                + "; ".join(details) + ".")
        if not any(self._totals[summary.run.directory] for summary in selection.runs):
            note += " Zero counted lightpaths in the defined bands; diamonds mark zero totals."
        if excluded:
            note += " Excluded runs: " + "; ".join(excluded)
        self.status_label.setText(note + ("\n" + self.presentation.details_text if self.presentation.details_text else ""))

    def _show_message(self, message, details=()):
        self.canvas.clear_hover_tooltip()
        self.canvas.presentation.clear()
        self.figure.clear()
        self.toolbar.update()
        self._rendered_selection = None
        self._outlines = {}
        self._zero_markers = {}
        self._bars = {}
        self._count_labels = []
        self._hover_appearances = {}
        self.canvas.hide()
        self.toolbar.hide()
        self.message_label.setText(message)
        self.message_label.show()
        self.status_label.setText("; ".join(details))
