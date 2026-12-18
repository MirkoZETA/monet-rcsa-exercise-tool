"""Internal built-in scientific rendering. Immutable inputs, ordinary Matplotlib figures, no Qt canvas."""
from dataclasses import dataclass
from monet_gui.plot_presentation_config import PlotAppearance, PlotPresentation, resolve_presentation, run_label_color
from textwrap import fill
from matplotlib.figure import Figure
from monet_gui.ui.scientific_explanations import ViolinPlotLegend, PercentDifferenceCaption, PopulationCaption, POPULATION_CAPTIONS
from matplotlib.backends.backend_agg import FigureCanvasAgg
from monet_gui.ui.box_legend import BoxPlotLegend
from monet_gui.ui.scientific_rendering import (
    capacity_axes, capacity_segments, link_boxes, style_link_box,
    gsnr_violin, style_violin, bitrate_segments, bitrate_total, bitrate_axes,
    PLOT_DEFINITIONS, style_lightpath_box, apply_presentation, apply_legend_visibility, demand_difference_background,
)

SUPPORTED_PLOTS = ('link_utilization_box', 'fiber_utilization_box',
                   'demand_capacity_tbps', 'demand_capacity_percent', 'demand_difference_gbps',
                   'demand_difference_percent', 'lightpath_bitrate_groups', 'lightpath_length',
                   'lightpath_gsnr', 'lightpath_margin', 'lightpath_efficiency')


@dataclass(frozen=True)
class ExportSeries:
    label: str
    color: str
    values: tuple
    fallback: bool = False
    total: int = 0


@dataclass(frozen=True)
class ExportSnapshot:
    plot_id: str
    series: tuple[ExportSeries, ...]
    message: str = ''
    presentation: PlotPresentation | None = None
    appearance: PlotAppearance = PlotAppearance()


def _rendered_items(plot_id, panel):
    if plot_id == 'link_utilization_box':
        result = getattr(panel, '_rendered_result', None)
        return tuple(s for s in result.series if len(s.observations) >= 2) if result else ()
    result = getattr(panel, '_rendered_selection', None)
    if not result:
        return ()
    if plot_id == 'fiber_utilization_box':
        return tuple(panel._included)
    if plot_id == 'lightpath_bitrate_groups':
        return result.runs
    return tuple(getattr(panel, '_prepared', ()))


def _series_with_runs(plot_id, items):
    if plot_id == 'fiber_utilization_box':
        return tuple(item[0] for item in items)
    if plot_id in ('link_utilization_box', 'lightpath_bitrate_groups'):
        return items
    return tuple(item.summary for item in items)


def export_contributors(plot_id, panel):
    """Read the identity of the simulations contributing to the current plot."""
    return tuple(item.run for item in _series_with_runs(plot_id, _rendered_items(plot_id, panel)))


def snapshot_panel(plot_id, panel):
    """Adapter for an already-current panel: no readers, refresh or live artist access.

    Caller must bring the panel current before capture. Appearance and numbers are
    copied as immutable scalar tuples; later GUI changes cannot change the snapshot.
    """
    if plot_id not in SUPPORTED_PLOTS:
        raise ValueError('Unsupported detached built-in plot.')
    items = _rendered_items(plot_id, panel)
    runs = _series_with_runs(plot_id, items)
    if not panel.active_runs.recheck(tuple(item.run for item in runs)):
        raise ValueError('A contributing simulation is no longer scientifically eligible.')
    totals = None
    if plot_id == 'link_utilization_box':
        values = [tuple(float(v) for v in s.observations) for s in items]
        fallbacks = [False] * len(items)
    elif plot_id == 'fiber_utilization_box':
        values = [tuple(item[2]) for item in items]
        fallbacks = [False] * len(items)
    elif plot_id == 'lightpath_bitrate_groups':
        values = [tuple(panel._counts[item.run.directory].categories) for item in runs]
        totals = [panel._totals[item.run.directory] for item in runs]
        fallbacks = [False] * len(runs)
    else:
        values = [tuple(item.values) if plot_id.startswith('demand_') else tuple(item.floats)
                  for item in items]
        fallbacks = [getattr(item, 'fallback', False) for item in items]
    for item in runs:
        item.run.check_current(reports=True)
    names = [panel.active_runs.appearance(item.run).display_name for item in runs]
    # Legacy duplicate names remain separate without leaking run IDs into axes.
    labels, used = [], set(names)
    for name in names:
        label, ordinal = name, 1
        if names.count(name) > 1:
            while f"{name} [{ordinal}]" in used:
                ordinal += 1
            label = f"{name} [{ordinal}]"
            used.add(label)
        labels.append(label)
    appearance = panel.canvas.appearance
    series = tuple(ExportSeries(label, appearance.series_color(panel.active_runs.appearance(run.run).color),
                                value, fallback, total)
                   for run, label, value, fallback, total in zip(runs, labels, values, fallbacks, totals or [0]*len(runs), strict=True))
    return ExportSnapshot(plot_id, series, panel.message_label.text() if not series else '',
                          presentation=getattr(panel, 'presentation', None), appearance=appearance)


def render_export(snapshot, *, figsize=(10, 6)):
    """Create a detached complete view. Caller owns/clears the returned Figure.

    Matplotlib recomputes box statistics/KDE from the same prepared populations.
    No report-period/count annotation is added. Rendering failures clear owned artists.
    """
    if snapshot.plot_id not in SUPPORTED_PLOTS:
        raise ValueError('Unsupported detached built-in plot.')
    figure = Figure(figsize=figsize, layout='constrained')
    try:
        return _render_export(snapshot, figure)
    except BaseException:
        figure.clear()
        raise


def _render_export(snapshot, figure):
    canvas = FigureCanvasAgg(figure)
    axes = figure.add_subplot(111)
    if not snapshot.series:
        axes.set_axis_off()
        axes.text(.5, .5, fill(snapshot.message or 'No plottable observations.', 70),
                  ha='center', va='center', transform=axes.transAxes)
        canvas.draw()
        return figure
    key = snapshot.plot_id
    presentation = snapshot.presentation or resolve_presentation(key)
    visible = snapshot.appearance.show_legend
    if key in ('demand_capacity_tbps', 'demand_capacity_percent'):
        for index, series in enumerate(snapshot.series, 1):
            satisfied, under = series.values
            capacity_segments(axes, index, satisfied, under, series.color, first_run=index == 1)
            if satisfied == 0 and under == 0:
                axes.scatter([index], [0], s=22, color=series.color, zorder=3)
        capacity_axes(axes, 'Tbps' if key == 'demand_capacity_tbps' else '%', len(snapshot.series), presentation)
    elif key == 'lightpath_bitrate_groups':
        for index, series in enumerate(snapshot.series, 1):
            bitrate_segments(axes, index, series.values)
            marker = bitrate_total(axes, index, series.total)
            if marker is not None:marker.set_color(series.color)
        bitrate_axes(axes, len(snapshot.series), max(s.total for s in snapshot.series), presentation)
    elif key in PLOT_DEFINITIONS:
        _, _, metric, kind = PLOT_DEFINITIONS[key]
        fallbacks = []
        for index, series in enumerate(snapshot.series, 1):
            if kind == 'box':
                artist = link_boxes(axes, [series.values], positions=[index])
                style_lightpath_box(artist, series.color)
            else:
                artist, fallback = gsnr_violin(axes, series.values, index, series.fallback)
                fallbacks.append(fallback)
                style_violin(artist, series.color)
        axes.set_xlim(.45, len(snapshot.series)+.55)
        if metric == 'operational_margin':axes.axhline(0, color='#8798a6', linewidth=.85, zorder=0)
        if kind == 'box':
            if visible:
                BoxPlotLegend(axes,presentation.legend_labels).apply(figure.bbox.width, canvas.get_renderer())
        else:
            ViolinPlotLegend(axes,density=any(not value for value in fallbacks),fallback=any(fallbacks),
                             zero_margin=metric == 'operational_margin', labels=presentation.legend_labels,
                             density_text=presentation.density_text).apply(figure.bbox.width, canvas.get_renderer(),
                                                                            visible=visible)
    else:
        artists = link_boxes(axes, [[float(v) for v in s.values] for s in snapshot.series])
        for index, series in enumerate(snapshot.series):style_link_box(artists, index, series.color)
        if key == 'link_utilization_box':
            axes.set_ylim(bottom=0)
        elif key == 'fiber_utilization_box':
            axes.set_xlim(.45, len(snapshot.series)+.55)
        else:
            demand_difference_background(axes)
        if visible:
            BoxPlotLegend(axes,presentation.legend_labels).apply(figure.bbox.width, canvas.get_renderer())
    if key in POPULATION_CAPTIONS:
        PopulationCaption(axes,key,presentation.population_text).apply(figure.bbox.width,canvas.get_renderer())
    if key == 'demand_difference_percent':
        PercentDifferenceCaption(axes,presentation.percentage_text).apply(figure.bbox.width,canvas.get_renderer())
    # Preserve full names in this independent layout.
    axes.set_xticks(range(1, len(snapshot.series)+1),
                    [fill(s.label, max(14, 80//len(snapshot.series))) for s in snapshot.series])
    for tick, series in zip(axes.get_xticklabels(), snapshot.series, strict=True):
        tick.set_color(run_label_color(series.color))
    axes.grid(axis='y', color='#dce4eb', linewidth=.7)
    axes.set_axisbelow(True)
    apply_presentation(axes,presentation)
    axes.grid(snapshot.appearance.grid_visible(presentation), axis='y')
    apply_legend_visibility(axes, visible, key)
    canvas.draw()  # Complete detached layout before the unchanged safe save service.
    return figure
