"""One custom chart renderer for live panels and immutable detached exports."""

from dataclasses import dataclass
from math import ceil, floor
from textwrap import fill

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.collections import PolyCollection
from matplotlib.figure import Figure
from matplotlib.font_manager import FontProperties
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import FixedLocator, FuncFormatter, MaxNLocator
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

from monet_gui.application.custom_plot_data import CustomPlotData, Selection, period_label, row_summary
from monet_gui.application.custom_plots import AGGREGATIONS, CHARTS, ORDERS, SCALES, validate_definition
from monet_gui.plot_presentation_config import BOX_LABELS, PlotAppearance, PlotPresentation, run_label_color
from monet_gui.ui.box_inspection import box_summary_hit, rendered_box_summary
from monet_gui.ui.box_legend import BoxPlotLegend
from monet_gui.ui.custom_plot_builder import CHART_HELP
from monet_gui.ui.plot_common import PlotNavigationToolbar, PlotStatus, run_display_labels, run_legend_labels
from monet_gui.ui.plot_presentation import ResponsivePlotCanvas, live_plot_figure, _wrap
from monet_gui.ui.scientific_explanations import PopulationCaption
from monet_gui.ui.scientific_rendering import adaptive_bar_width, link_boxes, style_link_box


_MARKERS = ('o', '^', 's', 'D', 'v', 'P', 'X')
_LINE_STYLES = ('-', '--', '-.', ':')
_MARKER_NAMES = ('circle', 'up triangle', 'square', 'diamond', 'down triangle', 'plus', 'cross')
_LINE_NAMES = ('solid', 'dashed', 'dash-dot', 'dotted')


def chart_presentation(definition):
    xlabel = definition.x_label or definition.x or 'Simulation'
    ylabel = definition.y_label or definition.y or 'Row count'
    if definition.aggregation in ('mean', 'sum'):
        ylabel = f'{AGGREGATIONS[definition.aggregation]} · {ylabel}'
    elif definition.y_label and not definition.uses_y:
        ylabel += ' (row count)'
    return PlotPresentation(figure_title=definition.title or definition.name, x_label=xlabel, y_label=ylabel)


@dataclass(frozen=True)
class SnapshotSeries:
    label: str
    color: str
    n: int
    observations: tuple


@dataclass(frozen=True)
class CustomSnapshot:
    chart: str
    presentation: PlotPresentation
    appearance: PlotAppearance
    caption: str
    series: tuple[SnapshotSeries, ...]
    edges: tuple
    x_scale: str
    y_scale: str


@dataclass
class ChartArtists:
    axes: object
    marks: tuple
    boxes: dict | None
    bars: dict


class _CategoryLocator(MaxNLocator):
    """Keep short run groups labelled in a dense bar chart and follow zoom."""

    def __init__(self, positions, groups):
        super().__init__(nbins=7, integer=True)
        self.positions = positions
        self.groups = groups

    def tick_values(self, vmin, vmax):
        lower, upper = sorted((vmin, vmax))
        ticks = [value for value in super().tick_values(lower, upper)
                 if lower <= value <= upper and value in self.positions]
        spacing = (upper - lower) / 14
        for start, end in self.groups:
            left, right = max(lower, start), min(upper, end)
            if left <= right and not any(left <= value <= right for value in ticks):
                middle = round((left + right) / 2)
                if left <= middle <= right and all(abs(middle - value) >= spacing for value in ticks):
                    ticks.append(middle)
        return sorted(ticks)


def _category_label(value):
    return ('True' if value else 'False') if type(value) is bool else str(value)


def _trim(text, width):
    return text if len(text) <= width else f'{text[:width-1]}…'


class _BarCollection(PolyCollection):
    """Retain one collection per run, even for large CSV populations."""

    def __init__(self, observations, start, baseline):
        self.positions = np.arange(start, start + len(observations))
        heights = np.array([row.y for row in observations])
        bases = np.full_like(heights, baseline, dtype=float)
        self.width = .8
        left, right = self.positions - .4, self.positions + .4
        self.vertices = np.stack((np.column_stack((left, bases)), np.column_stack((left, heights)),
                                  np.column_stack((right, heights)), np.column_stack((right, bases))), axis=1)
        super().__init__(self.vertices, linewidths=0)

    def draw(self, renderer):
        width = adaptive_bar_width(self.axes, renderer, .8)
        if width != self.width:
            self.width = width
            self.vertices[:, :2, 0] = (self.positions - width / 2)[:, None]
            self.vertices[:, 2:, 0] = (self.positions + width / 2)[:, None]
            self.set_verts(self.vertices)
        super().draw(renderer)

    def contains_bar(self, position, x, y):
        if y is None or not self.get_visible():
            return False
        left_bottom, _, right_top, _ = self.vertices[position - self.positions[0]]
        left, baseline = left_bottom
        right, value = right_top
        lower, upper = sorted((baseline, value))
        return left <= x <= right and lower < upper and lower <= y <= upper


def _bars(axes, observations, start, baseline):
    bars = _BarCollection(observations, start, baseline)
    axes.add_collection(bars)
    return bars


def _draw_chart(figure, snapshot):
    axes = figure.add_subplot(111)
    axes.set_title(snapshot.presentation.figure_title, fontsize='medium')
    axes.set_xlabel(snapshot.presentation.x_label)
    axes.set_ylabel(snapshot.presentation.y_label)
    for text in (axes.title, axes.xaxis.label, axes.yaxis.label):
        text.set_parse_math(False)
        text.set_usetex(False)
    axes.set_axisbelow(True)
    axes.grid(axis='y', color='#dce4eb', linewidth=.7)
    axes.set_xscale(snapshot.x_scale)
    axes.set_yscale(snapshot.y_scale)
    chart = snapshot.chart
    marks, bars, box_artists, groups = [], {}, None, []
    bar_base = 0
    if chart == 'bar' and snapshot.y_scale == 'log':
        bar_base = min(row.y for item in snapshot.series for row in item.observations) / 2
    if chart == 'box':
        box_artists = link_boxes(axes, [[point.y for point in item.observations] for item in snapshot.series])
        axes.set_xticks(range(1, len(snapshot.series) + 1))
        axes.set_xlim(.45, len(snapshot.series) + .55)
    position = 1
    for index, item in enumerate(snapshot.series):
        if chart == 'box':
            break
        x, y = zip(*item.observations, strict=True)
        if chart == 'scatter':
            artist = axes.scatter(x, y, marker=_MARKERS[index % len(_MARKERS)], s=19, alpha=.72, linewidths=0)
        elif chart == 'line':
            artist, = axes.plot(x, y, marker=_MARKERS[index % len(_MARKERS)], markersize=3,
                                linestyle=_LINE_STYLES[index % len(_LINE_STYLES)], linewidth=1.1)
        elif chart == 'histogram':
            heights, _ = np.histogram(x, bins=snapshot.edges)
            if snapshot.y_scale == 'log':
                heights = np.where(heights > 0, heights, np.nan)
            artist = axes.stairs(heights, snapshot.edges, linewidth=1.4,
                                 baseline=None if snapshot.y_scale == 'log' else 0,
                                 linestyle=_LINE_STYLES[index % len(_LINE_STYLES)])
        else:
            artist = _bars(axes, item.observations, position, bar_base)
            groups.append((position, position + len(item.observations) - 1))
            if index:
                axes.axvline(position - 1.5, color='#a6b3be', linewidth=.8)
            for category, value in item.observations:
                bars[position] = (index, _category_label(category), value)
                position += 1
            position += 2
        marks.append(artist)
    if bars:
        axes.autoscale_view()
        axes.set_xlim(.45, max(bars) + .55)
        axes.xaxis.set_major_locator(FixedLocator(tuple(bars)) if len(bars) <= 8 else _CategoryLocator(bars, groups))

        def category_tick(value, _position):
            entry = bars.get(value)
            if entry is None:
                return ''
            index, category, _ = entry
            return _trim(category, 11) + (f'\n[{index + 1}]' if len(snapshot.series) > 1 else '')

        axes.xaxis.set_major_formatter(FuncFormatter(category_tick))
        axes.tick_params(axis='x', labelsize='small', labelfontfamily='sans-serif')
        for tick in axes.get_xticklabels():
            tick.set_parse_math(False)
            tick.set_usetex(False)
    if chart in ('histogram', 'bar') and snapshot.y_scale != 'log':
        axes.set_ylim(bottom=0 if chart == 'histogram' or all(row.y >= 0 for item in snapshot.series
                                                              for row in item.observations) else None)
    return ChartArtists(axes, tuple(marks), box_artists, bars)


def _style_chart(artists, snapshot, *, compact):
    axes = artists.axes
    appearance = snapshot.appearance
    previous = axes.get_legend()
    if previous is not None:
        previous.remove()
    axes.grid(appearance.grid_visible(snapshot.presentation), axis='y')
    if artists.boxes is not None:
        for index, item in enumerate(snapshot.series):
            style_link_box(artists.boxes, index, item.color)
        return
    for mark, item in zip(artists.marks, snapshot.series, strict=True):
        mark.set_color(item.color)
    handles = ([Patch(color=item.color) for item in snapshot.series]
               if snapshot.chart == 'bar' else artists.marks)
    return _SeriesLegend(axes, handles, snapshot.series, compact=compact)


class _SeriesLegend:
    """Keep the run key above the data, with a bounded live presentation."""

    def __init__(self, axes, handles, series, *, compact):
        self.axes = axes
        self.handles = handles
        self.series = series
        self.compact = compact
        self.font = FontProperties(size='small')
        self.artist = None
        self.layout = None

    def _layout(self, width, height, renderer):
        measure = lambda text: renderer.get_text_width_height_descent(text, self.font, False)[0]
        spacing = renderer.points_to_pixels(self.font.get_size_in_points() * 3)
        available = max(spacing * 2, width - renderer.points_to_pixels(65))
        size = len(self.series)

        def columns(labels):
            longest = max(measure(line) for label in labels for line in label.splitlines())
            return min(size, int(available / (longest + spacing)))

        if self.compact:
            row_height = renderer.points_to_pixels(self.font.get_size_in_points() * 1.65)
            rows = max(1, floor(height * .15 / row_height))
            labels = [f'[{i}] {_trim(item.label, 23)} · n={item.n}'
                      for i, item in enumerate(self.series, 1)]
            counts = [f'[{i}] n={item.n}' for i, item in enumerate(self.series, 1)]
            keys = [f'[{i}]' for i in range(1, size + 1)]
            for candidate in (labels, counts, keys):
                count = columns(candidate)
                if count and ceil(size / count) <= rows:
                    return tuple(candidate), count, False
            summary = _wrap(f'{size} simulations · Series key in Plot Info', available - spacing,
                            renderer, self.font, break_long_words=True)
            return (summary,), 1, True

        count = min(size, max(1, int(available / renderer.points_to_pixels(150))))
        budget = max(spacing, available / count - spacing)
        labels = [_wrap(f'[{i}] {item.label} · n={item.n}', budget, renderer, self.font,
                        break_long_words=True) for i, item in enumerate(self.series, 1)]
        return tuple(labels), count, False

    def apply(self, width, height, renderer, *, visible=True):
        if not visible:
            if self.artist is not None:
                self.artist.set_visible(False)
            self.axes.set_title(self.axes.get_title(), pad=6)
            return
        layout = self._layout(width, height, renderer)
        if self.layout != layout:
            labels, columns, summary = layout
            handles = [Line2D([], [], linestyle='none')] if summary else self.handles
            self.artist = self.axes.legend(handles, labels, loc='lower center',
                bbox_to_anchor=(.5, 1), frameon=False, fontsize=self.font.get_size_in_points(),
                ncols=columns, handlelength=0 if summary else 1.4, columnspacing=.7,
                borderaxespad=.35, handletextpad=.5, labelspacing=.3, borderpad=.25)
            for index, text in enumerate(self.artist.get_texts()):
                text.set_parse_math(False)
                text.set_usetex(False)
                if not summary:
                    text.set_color(run_label_color(self.series[index].color))
            self.layout = layout
        self.artist.set_visible(True)
        padding = self.artist.get_window_extent(renderer).height / renderer.points_to_pixels(1)
        self.axes.set_title(self.axes.get_title(), pad=padding + 8)


def render_custom_export(snapshot, *, figsize):
    """Render the immutable scientific inputs into an Agg figure independent of Qt."""
    figure = Figure(figsize=figsize, layout='constrained')
    canvas = FigureCanvasAgg(figure)
    try:
        artists = _draw_chart(figure, snapshot)
        legend = _style_chart(artists, snapshot, compact=False)
        axes = artists.axes
        renderer = canvas.get_renderer()
        if legend is not None:
            legend.apply(*figure.bbox.size, renderer, visible=snapshot.appearance.show_legend)
        if artists.boxes is not None:
            axes.set_xticks(range(1, len(snapshot.series)+1),
                            [f'{fill(item.label, max(12, 72//len(snapshot.series)))}\nn={item.n}'
                             for item in snapshot.series])
            for tick, item in zip(axes.get_xticklabels(), snapshot.series, strict=True):
                tick.set_parse_math(False)
                tick.set_usetex(False)
                tick.set_color(run_label_color(item.color))
            if snapshot.appearance.show_legend:
                BoxPlotLegend(axes, BOX_LABELS).apply(figure.bbox.width, renderer)
        PopulationCaption(axes, '', snapshot.caption).apply(figure.bbox.width, renderer)
        canvas.draw()
    except BaseException:
        figure.clear()
        raise
    return figure


class CustomPlotPanel(QWidget):
    def __init__(self, definition, active_runs, parent=None):
        super().__init__(parent)
        self.active_runs = active_runs
        self.data = CustomPlotData()
        self.definition_revision = 0
        self.figure = live_plot_figure()
        self.canvas = ResponsivePlotCanvas(self.figure, compact_axis_labels=True)
        self.toolbar = PlotNavigationToolbar(self.canvas, self, enabled=True)
        self.set_definition(definition)
        self.status_label = PlotStatus(self)
        self.canvas.presentation.status = self.status_label
        self.message_label = QLabel(self)
        self.message_label.setTextFormat(Qt.TextFormat.PlainText)
        self.message_label.setWordWrap(True)
        self.message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message_label.setStyleSheet('color: #40566a;')
        self.artists = None
        self.selection = Selection()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.addWidget(self.toolbar)
        layout.addWidget(self.canvas, 1)
        layout.addWidget(self.message_label, 1)
        layout.addWidget(self.status_label)
        self.canvas.mpl_connect('motion_notify_event', self._hover)
        self.canvas.mpl_connect('resize_event', self.canvas.clear_hover_tooltip)
        for mode in ('pan', 'zoom'):
            self.toolbar._actions[mode].toggled.connect(self.canvas.clear_hover_tooltip)

    def set_definition(self, definition):
        self.definition = definition
        self.definition_revision += 1
        self.canvas.plot_id = definition.plot_id
        self.canvas.appearance = definition.appearance
        try:
            validate_definition(definition)
        except ValueError:
            self.presentation = PlotPresentation()
        else:
            self.presentation = chart_presentation(definition)

    def sources_current(self):
        return self.data.sources_current()

    def contributors(self):
        return tuple(item.run for item in self.selection.series)

    def _caption(self):
        mode = self.definition.period_mode
        name = ('Latest period per run' if mode == 'latest' else f'Period {self.definition.period}'
                if mode == 'specific' else 'All records')
        n = sum(item.n for item in self.selection.series)
        return f'{self.definition.report} · {name} · {n:,} contributing rows'

    def snapshot(self):
        labels = run_display_labels(self.selection.series, self.active_runs)
        appearance = self.canvas.appearance
        series = tuple(SnapshotSeries(label if self.definition.period_mode == 'all' else f'{label} · p={item.period}',
                                      appearance.series_color(self.active_runs.appearance(item.run).color),
                                      item.n, item.observations)
                       for label, item in zip(labels, self.selection.series, strict=True))
        return CustomSnapshot(self.definition.chart, self.presentation, appearance, self._caption(),
                              series, self.selection.edges, self.definition.x_scale, self.definition.y_scale)

    def refresh(self):
        self.selection = self.data.select(self.definition, self.active_runs)
        self.canvas.clear_hover_tooltip()
        self.canvas.presentation.clear()
        self.figure.clear()
        self.toolbar.update()
        self.artists = None
        if not self.selection.series:
            self.canvas.hide()
            self.message_label.setText(self.selection.message)
            self.message_label.show()
        else:
            snapshot = self.snapshot()
            self.artists = _draw_chart(self.figure, snapshot)
            self.canvas.presentation.set_population_caption(self.artists.axes, self.definition.plot_id, snapshot.caption)
            self.message_label.hide()
            self.canvas.show()
        self.toolbar.update_visibility()
        self.refresh_appearance()

    def refresh_appearance(self):
        self.canvas.clear_hover_tooltip()
        if self.artists is not None:
            artists = self.artists
            snapshot = self.snapshot()
            legend = _style_chart(artists, snapshot, compact=True)
            if legend is not None:
                self.canvas.presentation.set_series_legend(artists.axes, legend)
            if artists.boxes is not None:
                items = snapshot.series
                labels = [f'{item.label}\nn={item.n}' for item in items]
                for tick in artists.axes.get_xticklabels():
                    tick.set_usetex(False)
                self.canvas.presentation.set_ticks(artists.axes, labels, [item.color for item in items])
                self.canvas.presentation.set_box_legend(artists.axes, BOX_LABELS)
            self.canvas.draw_idle()
        self._update_details()

    def _update_details(self):
        selection, definition = self.selection, self.definition
        lines = []
        if selection.series:
            count = len(selection.series)
            counts = ', '.join(f'n={item.n}' for item in selection.series[:3])
            if count > 3:
                counts += ', …'
            lines.append(f'{count} contributing {"simulation" if count == 1 else "simulations"} · {counts}.')
            lines.append(self._caption() + '.')
            lines.append(f'{CHARTS[definition.chart]}. {CHART_HELP[definition.chart]}')
            lines.append('Interpret field meanings and units using the source report.')
            for key, column in (('X', definition.x), ('Y', definition.y)):
                if column is not None:
                    lines.append(f'{key} · {column!r}')
            if definition.chart in ('bar', 'line', 'scatter'):
                lines.append(f'Aggregation · {AGGREGATIONS[definition.aggregation]}.')
                lines.append(f'Order · {ORDERS[definition.order]}.')
            if definition.chart == 'histogram':
                lines.append(f'Bins · {definition.bins}.')
            for axis, scale in (('X', definition.x_scale), ('Y', definition.y_scale)):
                if axis == 'Y' or definition.chart not in ('bar', 'box'):
                    lines.append(f'{axis} scale · {SCALES[scale]}.')
            for index, (label, item) in enumerate(zip(run_legend_labels(selection.series, self.active_runs),
                                                      selection.series, strict=True)):
                lines.append(f'[{index+1}] {label} · {period_label(definition, item)} · n={item.n}. {row_summary(item)}')
                if definition.chart != 'box':
                    color = self.canvas.appearance.series_color(self.active_runs.appearance(item.run).color)
                    style = [color]
                    if definition.chart in ('scatter', 'line'):
                        style.append(_MARKER_NAMES[index % len(_MARKERS)] + ' marker')
                    if definition.chart in ('line', 'histogram'):
                        style.append(_LINE_NAMES[index % len(_LINE_STYLES)] + ' line')
                    lines.append('Series appearance: ' + ', '.join(style))
                if self.artists.boxes is not None:
                    summary = rendered_box_summary(self.artists.boxes, index)
                    if summary:
                        lines.extend(summary.lines(''))
        if selection.excluded:
            lines.append('Excluded runs:' if selection.series else 'Some runs could not contribute.')
            lines.extend(self._run_note(run, reason) for run, reason in selection.excluded)
        warning = bool(selection.excluded or any(
            item.missing or item.invalid or item.log_rows or item.invalid_periods for item in selection.series))
        self.status_label.setText('\n'.join(lines), warning=warning)

    def _run_note(self, run, note):
        return f'{self.active_runs.appearance(run).display_name} ({run.run_id}) · {note}'

    def _hover(self, event):
        tooltip = ''
        artists = self.artists
        if artists is not None and not self.toolbar.mode and event.inaxes is artists.axes and event.xdata is not None:
            index = floor(event.xdata + .5) - 1
            if artists.boxes is not None and 0 <= index < len(self.selection.series):
                if box_summary_hit(artists.boxes, index, event):
                    summary = rendered_box_summary(artists.boxes, index)
                    if summary:
                        tooltip = '\n'.join(summary.lines(''))
            elif artists.bars:
                entry = artists.bars.get(index + 1)
                if entry is not None and artists.marks[entry[0]].contains_bar(index + 1, event.xdata, event.ydata):
                    index, category, value = entry
                    tooltip = f'{category} · {self.presentation.y_label}: {value:.6g}'
            if tooltip:
                item = self.selection.series[index]
                caption = f'{period_label(self.definition, item)} · n={item.n}'
                tooltip = '\n'.join((run_legend_labels((item,), self.active_runs)[0], caption, tooltip))
        self.canvas.set_hover_tooltip(tooltip)
