"""Width-aware text presentation on existing scientific figures and artists.

The canvas applies text before constrained layout, including the first draw at a
new size. It has no run-model subscription, reader, statistics, or redraw timer.
"""

from hashlib import sha256

from matplotlib import rcParams
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PyQt6 import sip
from PyQt6.QtGui import QCursor
from PyQt6.QtWidgets import QToolTip
from monet_gui.plot_presentation_config import PlotAppearance, run_label_color
from monet_gui.ui.scientific_rendering import apply_legend_visibility
from monet_gui.ui.theme import interface_size_factor


def live_plot_figure(*, figsize=None):
    # QtAgg uses the full widget DPR for its pixel buffer and input.
    # Keep scientific points at the system scale when interface chrome grows.
    return Figure(figsize=figsize, dpi=rcParams['figure.dpi'] / interface_size_factor(), layout='constrained')


def _width(text, renderer, font):
    return renderer.get_text_width_height_descent(text, font, ismath=False)[0]


def _wrap(text, width, renderer, font, *, break_long_words=False):
    """Wrap at word boundaries without shortening scientific text or units."""
    lines = []
    for paragraph in text.split('\n'):
        line = ''
        for word in paragraph.split():
            candidate = f'{line} {word}' if line else word
            if line and _width(candidate, renderer, font) > width:
                lines.append(line)
                candidate = word
            while break_long_words and len(candidate) > 1 and _width(candidate, renderer, font) > width:
                # User labels can have a single token wider than the figure.
                length = 1
                while length < len(candidate) and _width(candidate[:length + 1], renderer, font) <= width:
                    length += 1
                lines.append(candidate[:length])
                candidate = candidate[length:]
            line = candidate
        lines.append(line)
    return '\n'.join(lines)


def _keys(labels):
    digests = [sha256(label.encode('utf-8')).hexdigest() for label in labels]
    length = 4
    while len({digest[:length] for digest in digests}) < len(set(labels)):
        length += 1
    return [f'[{digest[:length]}]' for digest in digests]


def _fit_labels(labels, budget, renderer, font):
    """Keep fitting names intact; compact others with an unambiguous Details key."""
    keys = _keys(labels)
    visible = []
    compact = False
    for label, key in zip(labels, keys, strict=True):
        plain = ' '.join(label.split())
        if _width(plain, renderer, font) <= budget:
            visible.append(plain)
            continue
        compact = True
        suffix = f'… {key}'
        low, high = 0, len(plain)
        while low < high:
            middle = (low + high + 1) // 2
            if _width(plain[:middle] + suffix, renderer, font) <= budget:
                low = middle
            else:
                high = middle - 1
        visible.append(plain[:low].rstrip() + suffix)
    details = ('Simulation label keys (full identities):\n' +
               '\n'.join(f'{key} {label}' for key, label in zip(keys, labels, strict=True))
               if compact else '')
    return visible, details


class ResponsivePlotCanvas(FigureCanvasQTAgg):
    """A Qt canvas with a small pre-layout text hook, not a plotting base class."""

    def __init__(self, figure, *, compact_axis_labels=False):
        super().__init__(figure)
        self.appearance = PlotAppearance()
        self.plot_id = None
        self.presentation = PlotPresentation(self, compact_axis_labels=compact_axis_labels)
        self.mpl_connect("figure_leave_event", self.clear_hover_tooltip)

    def draw(self):
        self.presentation.apply()
        axes = self.presentation.axes
        if self.appearance.show_grid is not None and axes is not None:
            axes.grid(self.appearance.show_grid, axis='y')
        super().draw()

    def set_hover_tooltip(self, text):
        """Update stored hover text and an already visible native Qt tooltip."""
        previous = self.toolTip()
        if text == previous:
            return
        self.setToolTip(text)
        # setToolTip alone does not update/dismiss a popup already on screen.
        # Leave unrelated widgets' native tooltips alone.
        if previous and QToolTip.isVisible() and QToolTip.text() == previous:
            if text:
                QToolTip.showText(QCursor.pos(), text, self)
            else:
                QToolTip.hideText()

    def clear_hover_tooltip(self, _event=None):
        self.set_hover_tooltip("")

    def _draw_idle(self):
        if sip.isdeleted(self) or not self.isVisible():
            self._draw_pending = False
            return
        super()._draw_idle()

    def showEvent(self, event):
        super().showEvent(event)
        self.draw_idle()

    def hideEvent(self, event):
        self.clear_hover_tooltip()
        super().hideEvent(event)


class PlotPresentation:
    def __init__(self, canvas, *, compact_axis_labels=False):
        self.canvas = canvas
        self.compact_axis_labels = compact_axis_labels
        self.status = None
        self.clear()

    def clear(self):
        self.axes = None
        self.labels = ()
        self.label_colors = ()
        self.annotations = ()
        self.box_legend = None
        self.violin_legend = None
        self.series_legend = None
        self.percent_caption = None
        self.population_caption = None
        self._scientific_text = {}
        if self.status is not None:
            self.status.set_presentation_details('')

    def set_ticks(self, axes, labels, colors):
        self._set_axes(axes)
        # Panels supply the existing final count annotation as a separate line.
        parts = [label.rsplit('\n', 1) for label in labels]
        self.labels = tuple(part[0] for part in parts)
        self.label_colors = tuple(map(run_label_color, colors))
        self.annotations = tuple(part[1] if len(part) == 2 else '' for part in parts)
        self.apply()

    def set_box_legend(self, axes, labels=None):
        from monet_gui.ui.box_legend import BoxPlotLegend
        self._set_axes(axes)
        if self.box_legend is None or (labels is not None and tuple(labels) != self.box_legend.labels):
            self.box_legend = BoxPlotLegend(axes, labels)
        self.apply()

    def set_violin_legend(self, axes, *, density, fallback, zero_margin=False, labels=None, density_text=None):
        from monet_gui.ui.scientific_explanations import ViolinPlotLegend
        self._set_axes(axes)
        if self.violin_legend is None:
            self.violin_legend = ViolinPlotLegend(axes,density=density,fallback=fallback,zero_margin=zero_margin,labels=labels,density_text=density_text)
        else:
            self.violin_legend.labels = labels or self.violin_legend.labels
            if density_text is not None:self.violin_legend.density_text = density_text
        self.apply()

    def set_series_legend(self, axes, legend):
        self._set_axes(axes)
        self.series_legend = legend
        self.apply()

    def set_percent_caption(self, axes, text=None):
        from monet_gui.ui.scientific_explanations import PercentDifferenceCaption
        self._set_axes(axes)
        if self.percent_caption is None:self.percent_caption = PercentDifferenceCaption(axes, text)
        elif text is not None:self.percent_caption.text = text
        self.apply()

    def set_population_caption(self, axes, plot_id, text=None):
        from monet_gui.ui.scientific_explanations import PopulationCaption
        self._set_axes(axes)
        if self.population_caption is None:self.population_caption = PopulationCaption(axes, plot_id, text)
        elif text is not None:self.population_caption.text = text
        self.apply()


    def _set_axes(self, axes):
        if axes is not self.axes:
            self.clear()
            self.axes = axes

    def _scientific_label(self, artist, budget, renderer):
        current = artist.get_text()
        original, presented = self._scientific_text.get(artist, (current, current))
        if current != presented:
            original = current  # A panel supplied a new scientific title/label.
        wrapped = _wrap(original, budget, renderer, artist.get_fontproperties(),
                        break_long_words=self.compact_axis_labels)
        if wrapped != current:
            artist.set_text(wrapped)
        self._scientific_text[artist] = (original, wrapped)

    def apply(self):
        axes = self.axes
        if axes is None or axes not in self.canvas.figure.axes:
            return
        renderer = self.canvas.get_renderer()
        width, height = self.canvas.figure.bbox.size
        details = ''
        if self.labels:
            ticks = axes.get_xticklabels()
            font = ticks[0].get_fontproperties()
            budget = max(45, (width - 180) / len(self.labels) - 16)
            visible, details = _fit_labels(self.labels, budget, renderer, font)
            texts = [label + ('\n' + annotation if annotation else '')
                     for label, annotation in zip(visible, self.annotations, strict=True)]
            if texts != [tick.get_text() for tick in ticks]:
                axes.set_xticklabels(texts)
            # Bounded horizontal labels avoid spending scarce height on rotation.
            for tick, color in zip(axes.get_xticklabels(), self.label_colors, strict=True):
                tick.set_rotation(0)
                tick.set_parse_math(False)
                tick.set_color(color)
        visible = self.canvas.appearance.show_legend
        if self.box_legend is not None:
            if visible:
                self.box_legend.apply(width, renderer)
            else:
                axes.set_title(axes.get_title(), pad=6)
        if self.violin_legend is not None:
            self.violin_legend.apply(width, renderer, visible=visible)
        if self.series_legend is not None:
            self.series_legend.apply(width, height, renderer, visible=visible)
        apply_legend_visibility(axes, visible, self.canvas.plot_id)
        if self.percent_caption is not None:
            self.percent_caption.apply(width, renderer)
        if self.population_caption is not None:
            self.population_caption.apply(width, renderer)
        self._scientific_label(axes.title, max(100, width - 90), renderer)
        # Leave room for title, ticks/counts and axis padding. Wrap only when the
        # original rotated label exceeds the remaining vertical text budget.
        if self.compact_axis_labels:
            scale = self.canvas.devicePixelRatioF() / interface_size_factor()
            self._scientific_label(axes.xaxis.label, max(90 * scale, width - 110 * scale), renderer)
            self._scientific_label(axes.yaxis.label, max(72 * scale, height - 108 * scale), renderer)
        else:
            self._scientific_label(axes.yaxis.label, max(65, height - 75), renderer)
        if self.status is not None:
            self.status.set_presentation_details(details)
