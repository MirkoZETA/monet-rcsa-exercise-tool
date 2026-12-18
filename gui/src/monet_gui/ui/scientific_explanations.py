"""Presentation-only explanations for the two violins and demand percentage box."""
from matplotlib.font_manager import FontProperties
from matplotlib.legend_handler import HandlerBase, HandlerLine2D
from matplotlib.lines import Line2D
from matplotlib.path import Path
from matplotlib.patches import PathPatch

PERCENT_DIFFERENCE_CAPTION = (
    'Difference (%) = 100 × (allocated − required) / required, per directional demand; '
    'zero-required demands omitted.')
DENSITY_NOTE = 'Width: relative density within each simulation;\nnot sample count.'
_COLOR = '#52616b'


class _Density:
    pass


class _Extrema:
    pass


class _DensityHandler(HandlerBase):
    def create_artists(self, legend, original, xd, yd, width, height, fontsize, trans):
        points = [(0.5,0),(.1,.25),(.15,.7),(.5,1),(.85,.7),(.9,.25),(.5,0)]
        path = Path([(x*width-xd,y*height-yd) for x,y in points])
        return [PathPatch(path,facecolor='#d6dde2',edgecolor=_COLOR,transform=trans)]


class _ExtremaHandler(HandlerBase):
    def create_artists(self, legend, original, xd, yd, width, height, fontsize, trans):
        x, low, high = width/2-xd, -yd, height-yd
        return [Line2D(xs,ys,color=_COLOR,linewidth=1,transform=trans)
                for xs,ys in (([x,x],[low,high]),([x-width*.25,x+width*.25],[low,low]),
                              ([x-width*.25,x+width*.25],[high,high]))]


class ViolinPlotLegend:
    def __init__(self, axes, *, density, fallback, zero_margin=False, labels=None, density_text=None):
        self.axes = axes
        self.density, self.fallback, self.zero_margin = density, fallback, zero_margin
        self.labels = labels or dict(density='Relative density',median='Median',extrema='Observed min–max',fallback='Median fallback',zero_margin='Zero reported margin')
        self.density_text = DENSITY_NOTE if density_text is None else density_text
        self.columns = None
        self.artist = None
        self.density_caption = None

    def apply(self, width, renderer, *, visible=True):
        density_text = self.density_text
        if self.density and '\n' in density_text:
            compact_text = ' '.join(density_text.splitlines())
            text_width = renderer.get_text_width_height_descent(
                compact_text, FontProperties(size='small'), ismath=False)[0]
            if text_width <= width - 90:
                density_text = compact_text
        if not visible:
            if self.density and self.density_caption is None:
                self.density_caption = self.axes.annotate('', (.5, 1.01), xycoords='axes fraction',
                                                         ha='center', va='bottom', fontsize='small')
            height = 0
            if self.density_caption is not None:
                self.density_caption.set_visible(self.density)
                if self.density:
                    self.density_caption.set_text(density_text)
                    height = self.density_caption.get_window_extent(renderer).height
            self.axes.set_title(self.axes.get_title(), pad=6 + height * 72 / self.axes.figure.dpi)
            return
        if self.density_caption is not None:
            self.density_caption.set_visible(False)
        handles, labels = [], []
        if self.density:
            handles.extend([_Density(),Line2D([],[],color=_COLOR,linewidth=1.4),_Extrema()])
            labels.extend(self.labels[k] for k in ('density','median','extrema'))
        if self.fallback:
            handles.append(Line2D([],[],color=_COLOR,marker='D',markersize=5,linestyle='none'))
            labels.append(self.labels['fallback'])
        if self.zero_margin:
            handles.append(Line2D([],[],color='#8798a6',linewidth=.85))
            labels.append(self.labels['zero_margin'])
        columns = min(len(handles),3 if width >= 850 else 2)
        if columns != self.columns:
            self.artist = self.axes.legend(handles,labels,
                handler_map={_Density:_DensityHandler(),_Extrema:_ExtremaHandler(),Line2D:HandlerLine2D(numpoints=1)},
                loc='lower center',bbox_to_anchor=(.5,1),ncol=columns,fontsize='small',frameon=False,
                title=density_text if self.density else None,title_fontsize='small',
                handlelength=1.6,columnspacing=1.2,handletextpad=.5,borderaxespad=.4)
            self.columns = columns
        for artist, text in zip(self.artist.get_texts(), labels, strict=True):artist.set_text(text)
        if self.density:self.artist.set_title(density_text, prop={'size':'small'})
        height = self.artist.get_window_extent(renderer).height * 72 / self.axes.figure.dpi
        self.axes.set_title(self.axes.get_title(), pad=height + 8)


BITRATE_INTERVAL_LABELS = ('[100, 200) Gbps', '[200, 350) Gbps',
                           '[350, 500) Gbps', '[500, 600] Gbps')
WORKING_POPULATION = ('Valid metric observations: working lightpaths; '
                      'inactive included, backups excluded.')
POPULATION_CAPTIONS = {
    'lightpath_bitrate_groups': 'Counts: valid in-range working lightpaths; inactive included, backups excluded.',
    'fiber_utilization_box': 'Observations: directional link × fiber index.',
    **{key: WORKING_POPULATION for key in
       ('lightpath_length', 'lightpath_gsnr', 'lightpath_margin', 'lightpath_efficiency')},
}


class _FigureCaption:
    def __init__(self, axes, text):
        self.text = text
        self.artist = axes.figure.supxlabel(text,fontsize='small')
        self.artist.set_parse_math(False)

    def apply(self, width, renderer):
        # Measured wrapping, without changing the shared scientific wording.
        font = self.artist.get_fontproperties()
        lines, line = [], ''
        for word in self.text.split():
            candidate = (line+' '+word).strip()
            if line and renderer.get_text_width_height_descent(candidate,font,False)[0] > max(160,width-70):
                lines.append(line)
                line = word
            else:
                line = candidate
        lines.append(line)
        self.artist.set_text('\n'.join(lines))


class PercentDifferenceCaption(_FigureCaption):
    def __init__(self, axes, text=None):
        super().__init__(axes, PERCENT_DIFFERENCE_CAPTION if text is None else text)


class PopulationCaption(_FigureCaption):
    def __init__(self, axes, plot_id, text=None):
        super().__init__(axes, POPULATION_CAPTIONS[plot_id] if text is None else text)
