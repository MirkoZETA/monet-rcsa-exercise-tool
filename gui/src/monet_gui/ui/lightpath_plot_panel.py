"""Four report-backed lightpath distributions sharing one Qt panel."""

import math
from dataclasses import dataclass, replace
from decimal import Decimal

from monet_gui.ui.scientific_rendering import gsnr_violin, style_violin, violin_fallback, PLOT_DEFINITIONS, style_lightpath_box, link_boxes
from monet_gui.plot_presentation_config import resolve_presentation
from monet_gui.ui.scientific_rendering import apply_presentation
from matplotlib.figure import Figure
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

from monet_gui.application.active_runs import ActiveRuns
from monet_gui.application.lightpath_data import LightpathResults, LightpathRunSummary
from monet_gui.ui.plot_refresh import excluded_details, labelled_notes
from monet_gui.ui.plot_common import PlotNavigationToolbar, PlotStatus, run_legend_labels, run_display_labels, inspection_identity
from monet_gui.ui.plot_presentation import ResponsivePlotCanvas
from monet_gui.ui.box_inspection import box_summary_hit, rendered_box_summary, statistical_details


_BOX_INSPECTION = {
    "lightpath_length": ("Path length", "km"),
    "lightpath_efficiency": ("Allocated spectrum efficiency", "bit/s/Hz"),
}


def _axis_float(value: Decimal) -> float | None:
    try:
        number = float(value)
    except (OverflowError, ValueError):
        return None
    return number if math.isfinite(number) and (value == 0 or number != 0) else None


@dataclass(frozen=True)
class _PreparedRun:
    summary: LightpathRunSummary
    label: str
    values: tuple[Decimal, ...]
    floats: tuple[float, ...]
    fallback: bool
    unplottable: int


class LightpathPlotPanel(QWidget):
    def __init__(self, kind: str, active_runs: ActiveRuns, data: LightpathResults, parent=None, *, presentation=None):
        if kind not in PLOT_DEFINITIONS:
            raise ValueError(f"Unsupported lightpath plot: {kind}")
        super().__init__(parent)
        self.kind = kind
        self.active_runs = active_runs
        self.data = data
        self.presentation = presentation or resolve_presentation(kind)
        self._rendered_selection = None
        self._displayed_directories = ()
        self._artists = {}
        self._prepared = ()
        self._inspection_appearances = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 8)
        self.figure = Figure(figsize=(8, 5), layout="constrained")
        self.canvas = ResponsivePlotCanvas(self.figure)
        self.toolbar = PlotNavigationToolbar(self.canvas, self)
        if self.kind in _BOX_INSPECTION:
            self.canvas.mpl_connect("motion_notify_event", self._on_box_hover)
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
        if self.kind in _BOX_INSPECTION:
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
        title, ylabel, metric, plot_type = PLOT_DEFINITIONS[self.kind]
        self._detail_stats = {
            summary.run.directory: (len(summary.observations), summary.backup_count, summary.inactive_count,
                                    ", ".join(f"{count} {reason}" for reason, count in
                                              summary.issue_counts(metric).items()))
            for summary in selection.runs}
        excluded = [f"{self.active_runs.appearance(run).display_name} ({run.run_id}): {reason}"
                    for run, reason in selection.excluded]
        if selection.message:
            self._show_message(selection.message, excluded)
            return
        labels = run_legend_labels(selection.runs, self.active_runs)
        prepared = []
        omitted = []
        for summary, label in zip(selection.runs, labels, strict=True):
            source = summary.values(metric)
            pair = [(value, number) for value in source
                    if (number := _axis_float(value)) is not None]
            values = tuple(value for value, _ in pair)
            numbers = tuple(number for _, number in pair)
            if not numbers:
                reason = f"no valid plottable {ylabel} values"
                self._omitted_notes.append((summary.run, reason))
                omitted.append(f"{label}: {reason}")
                continue
            if plot_type == "box" and len(numbers) < 2:
                reason = "one valid lightpath; a box requires at least 2"
                self._omitted_notes.append((summary.run, reason))
                omitted.append(f"{label}: {reason}")
                continue
            fallback = plot_type == "violin" and violin_fallback(numbers)
            prepared.append(_PreparedRun(summary, label, values, numbers, fallback,
                                         len(source) - len(numbers)))
        prepared = tuple(prepared)
        if not prepared:
            self._show_message("No run has enough valid lightpath data for this plot.",
                               omitted + self._details(selection.runs, metric) + excluded)
            return
        directories = tuple(item.summary.run.directory for item in prepared)
        if selection == self._rendered_selection and directories == self._displayed_directories:
            prepared = tuple(_PreparedRun(item.summary, item.label, item.values, item.floats,
                                          old.fallback, item.unplottable)
                             for item, old in zip(prepared, self._prepared, strict=True))
            self._prepared = prepared
            self._update_appearance(prepared)
            self._set_status(selection, prepared, metric, plot_type, omitted, excluded)
            self.canvas.draw_idle()
            return
        self.figure.clear()
        self.toolbar.update()
        self._artists = {}
        self._prepared = prepared
        self.message_label.hide()
        self.canvas.show()
        self.toolbar.update_visibility()
        axes = self.figure.add_subplot(111)
        for index, item in enumerate(prepared, start=1):
            directory = item.summary.run.directory
            if plot_type == "box":
                self._artists[directory] = link_boxes(axes, [item.floats], positions=[index])
            else:
                artist, fallback = gsnr_violin(axes, item.floats, index, item.fallback)
                self._artists[directory] = artist
                if fallback and not item.fallback:
                    prepared = tuple(replace(p, fallback=True) if p is item else p for p in prepared)
        axes.grid(axis="y", color="#dce4eb", linewidth=0.7)
        axes.set_axisbelow(True)
        if metric == "operational_margin":
            axes.axhline(0, color="#8798a6", linewidth=0.85, zorder=0)
        axes.set_xlim(0.45, len(prepared) + 0.55)
        axes.set_xticks(range(1, len(prepared) + 1))
        self._rendered_selection = selection
        self._displayed_directories = directories
        self._prepared = prepared
        self._update_appearance(prepared)
        self._set_status(selection, prepared, metric, plot_type, omitted, excluded)
        self.canvas.draw_idle()

    def refresh_appearance(self):
        if self.kind in _BOX_INSPECTION:
            self.canvas.clear_hover_tooltip()
        selection = self._selection
        if selection is None:
            return
        _, _, metric, plot_type = PLOT_DEFINITIONS[self.kind]
        excluded = excluded_details(selection, self.active_runs)
        labels = {summary.run.directory: label for summary, label in
                  zip(selection.runs, run_legend_labels(selection.runs, self.active_runs), strict=True)}
        omitted = labelled_notes(self._omitted_notes, labels)
        if self._rendered_selection is None:
            details = excluded if selection.message else omitted + self._details(selection.runs, metric) + excluded
            self.status_label.setText("; ".join(details))
            return
        self._prepared = tuple(replace(item, label=labels[item.summary.run.directory]) for item in self._prepared)
        self._update_appearance(self._prepared)
        self._set_status(selection, self._prepared, metric, plot_type, omitted, excluded)
        self.canvas.draw_idle()

    def _update_appearance(self, prepared):
        if self.kind in _BOX_INSPECTION:
            self._inspection_appearances = {
                item.summary.run.directory: self.active_runs.appearance(item.summary.run) for item in prepared}
        axes = self.figure.axes[0]
        _,_,metric,plot_type=PLOT_DEFINITIONS[self.kind]
        if plot_type=='box':self.canvas.presentation.set_box_legend(axes,self.presentation.legend_labels)
        else:
            self.canvas.presentation.set_violin_legend(axes,
                density=any(not item.fallback for item in prepared),fallback=any(item.fallback for item in prepared),
                zero_margin=metric=='operational_margin',labels=self.presentation.legend_labels,density_text=self.presentation.density_text)
        self.canvas.presentation.set_population_caption(axes,self.kind,self.presentation.population_text)
        apply_presentation(axes,self.presentation)
        labels = run_display_labels([item.summary for item in prepared], self.active_runs)
        for item in prepared:
            color = self.active_runs.appearance(item.summary.run).color
            artist = self._artists[item.summary.run.directory]
            if isinstance(artist, dict) and "boxes" in artist:
                style_lightpath_box(artist, color)
            else:
                style_violin(artist, color)
        self.canvas.presentation.set_ticks(axes, labels)
        for tick, item in zip(axes.get_xticklabels(), prepared, strict=True):
            tick.set_color(self.active_runs.appearance(item.summary.run).color)

    def _details(self, runs, metric):
        details = []
        for summary in runs:
            label = f"{self.active_runs.appearance(summary.run).display_name} ({summary.run.run_id})"
            count, backups, inactive, reasons = self._detail_stats[summary.run.directory]
            details.append(f"{label}: {count} working rows, "
                           f"{backups} backup excluded, {inactive} inactive included"
                           + (f"; {reasons}" if reasons else ""))
        return details

    def _set_status(self, selection, prepared, metric, plot_type, omitted, excluded):
        note = (f"Period {selection.period} · all reported working lightpaths, including inactive; "
                "backup lightpaths excluded. ")
        if plot_type == "box":
            note += ("Median, Q1, Q3; whiskers reach observed values within 1.5 × IQR; "
                     "points beyond are outliers. ")
        else:
            note += ("Violin width estimates density from the observed values; diamonds mark "
                     "single or nearly constant samples where density is unsuitable. ")
        if metric == "spectrum_efficiency":
            note += "Reported bitrate (Gbps) / allocated bandwidth (GHz) = bit/s/Hz. "
        if metric == "operational_margin":
            note += "Reported operational margin is signed and used directly. "
        note += "; ".join(f"{item.label}: n={len(item.values)}"
                            + (" (median marker)" if item.fallback else "")
                            + (f" ({item.unplottable} axis-unplottable omitted)" if item.unplottable else "")
                            for item in prepared) + "."
        details = self._details(selection.runs, metric)
        if details:
            note += " Population/omissions: " + "; ".join(details) + "."
        if omitted:
            note += " Omitted runs: " + "; ".join(omitted) + "."
        if excluded:
            note += " Excluded runs: " + "; ".join(excluded)
        if self.kind in _BOX_INSPECTION:
            name, _ = _BOX_INSPECTION[self.kind]
            unit = self.presentation.unit
            note += "\n" + "\n".join(
                statistical_details(self._artists[item.summary.run.directory], [item.label],
                                    metric=name, unit=unit, entities="lightpaths", include_definition=index == 0)
                for index, item in enumerate(prepared))
        self.status_label.setText(note + ("\n" + self.presentation.details_text if self.presentation.details_text else ""))
        self.status_label.setToolTip(self.presentation.tooltip_text if plot_type == "violin" else "")

    def _on_box_hover(self, event):
        if (self.kind not in _BOX_INSPECTION or self._rendered_selection is None
                or not self.canvas.isVisible() or self.toolbar.mode or not self.figure.axes
                or event.inaxes is not self.figure.axes[0] or event.xdata is None or event.ydata is None):
            self.canvas.clear_hover_tooltip()
            return
        current = {run.directory: run for run in self.active_runs.visible_runs}
        for item, tick in zip(self._prepared, event.inaxes.get_xticklabels()):
            run = item.summary.run
            if (current.get(run.directory) is not run
                    or self.active_runs.appearance(run) != self._inspection_appearances[run.directory]):
                continue
            # Each retained dictionary contains this run's single box, at index
            # zero, regardless of its displayed x position or omitted runs.
            artists = self._artists.get(run.directory)
            summary = rendered_box_summary(artists, 0)
            if summary is not None and box_summary_hit(artists, 0, event):
                name, _ = _BOX_INSPECTION[self.kind]
                unit = self.presentation.unit
                identity = inspection_identity(tick, item.label)
                self.canvas.set_hover_tooltip(
                    self.presentation.tooltip_text + ("\n" if self.presentation.tooltip_text else "") +
                    f"Simulation: {identity}\n{name} ({unit}) · n = {len(item.values)}"
                    f" · period {self._rendered_selection.period}\nRendered (≈6 significant digits):\n"
                    + "\n".join(summary.lines(unit)))
                return
        self.canvas.clear_hover_tooltip()

    def _show_message(self, message, details=()):
        if self.kind in _BOX_INSPECTION:
            self.canvas.clear_hover_tooltip()
        self.canvas.presentation.clear()
        self.figure.clear()
        self.toolbar.update()
        self._rendered_selection = None
        self._displayed_directories = ()
        self._artists = {}
        self._prepared = ()
        self._inspection_appearances = {}
        self.canvas.hide()
        self.toolbar.hide()
        self.message_label.setText(message)
        self.message_label.show()
        self.status_label.setText("; ".join(details))
