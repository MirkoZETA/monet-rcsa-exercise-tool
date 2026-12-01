"""Neutral figure legend for the existing vertical 1.5×IQR box plots."""

from matplotlib.legend_handler import HandlerBase, HandlerLine2D
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle

from monet_gui.plot_presentation_config import BOX_LABELS as BOX_LEGEND_LABELS
_COLOR = '#52616b'


class _Whisker:
    pass


class _WhiskerHandler(HandlerBase):
    def create_artists(self, legend, original, xdescent, ydescent, width, height,
                       fontsize, trans):
        x, low, high = width/2-xdescent, -ydescent, height-ydescent
        cap = width*.22
        return [Line2D(xs, ys, color=_COLOR, linewidth=1, transform=trans)
                for xs, ys in (([x,x],[low,high]),
                               ([x-cap,x+cap],[low,low]),
                               ([x-cap,x+cap],[high,high]))]


class BoxPlotLegend:
    """Layout only; invoked before constrained layout by PlotPresentation."""

    def __init__(self, axes, labels=None):
        self.labels = tuple(labels or BOX_LEGEND_LABELS)
        self.axes = axes
        self.columns = None
        self.artist = None

    def apply(self, width, renderer):
        columns = 4 if width >= 850 else 2
        if columns != self.columns:
            self.artist = self.axes.legend(
                handles=[Rectangle((0,0),1,1,facecolor='#d6dde2',edgecolor=_COLOR),
                         Line2D([],[],color=_COLOR,linewidth=1.4), _Whisker(),
                         Line2D([],[],color=_COLOR,marker='o',markerfacecolor='none',
                                markersize=4,linestyle='none')],
                labels=self.labels,
                handler_map={_Whisker:_WhiskerHandler(), Line2D:HandlerLine2D(numpoints=1)},
                loc='lower center', bbox_to_anchor=(.5,1), ncol=columns,
                fontsize='small', frameon=False, handlelength=1.6,
                columnspacing=1.2, handletextpad=.5, borderaxespad=.4)
            self.columns = columns
        height = self.artist.get_window_extent(renderer).height
        self.axes.set_title(self.axes.get_title(), pad=height*72/self.axes.figure.dpi+10)
