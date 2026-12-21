"""Scientific drawing primitives shared by live panels and detached figures; no Qt."""
import math
from statistics import median
import numpy as np
from numpy.linalg import LinAlgError
from matplotlib.artist import Artist
from matplotlib.lines import Line2D
from matplotlib.patches import Patch, Rectangle
from monet_gui.ui.scientific_explanations import BITRATE_INTERVAL_LABELS

SATISFIED_COLOR = "#b6c5cf"
STATIC_LEGEND_PADDING = {
    "demand_capacity_tbps": 38, "demand_capacity_percent": 38, "lightpath_bitrate_groups": 50,
}


def adaptive_bar_width(axes, renderer, nominal):
    """Cap a categorical mark at 80 pt or 8% of very wide axes."""
    span = abs(axes.get_xlim()[1] - axes.get_xlim()[0])
    if axes.bbox.width <= 0:
        return nominal
    # Leave space for sparse categories even in compact plots. On a very wide
    # axes, a modest proportional cap keeps the marks visible at full size.
    maximum = min(max(renderer.points_to_pixels(80) / axes.bbox.width, .08), .22)
    return min(nominal, span * maximum)


class AdaptiveBar(Rectangle):
    """A centered categorical bar, sized against the final draw geometry."""

    def __init__(self, position, bottom, height, **kwargs):
        self.position = position
        super().__init__((position - .31, bottom), .62, height, **kwargs)
        self.sticky_edges.y.append(bottom)

    def draw(self, renderer):
        width = adaptive_bar_width(self.axes, renderer, .62)
        if width != self.get_width():
            self.set_x(self.position - width / 2)
            self.set_width(width)
        super().draw(renderer)


class _AdaptiveDistributionWidth(Artist):
    """Resize the original horizontal geometry before the distribution is drawn."""

    zorder = -1

    def __init__(self, center, nominal, *, paths=(), lines=(), collections=()):
        super().__init__()
        self.center = center
        self.nominal = self.width = nominal
        self.paths = [(path, path.vertices[:, 0].copy() - center) for path in paths]
        self.lines = [(line, np.asarray(line.get_xdata()).copy() - center) for line in lines]
        self.collections = [(collection, collection.get_segments()) for collection in collections]
        self.set_in_layout(False)

    def draw(self, renderer):
        width = adaptive_bar_width(self.axes, renderer, self.nominal)
        if width == self.width:
            return
        factor = width / self.nominal
        for path, offsets in self.paths:
            path.vertices[:, 0] = self.center + factor * offsets
        for line, offsets in self.lines:
            line.set_xdata(self.center + factor * offsets)
        for collection, original in self.collections:
            segments = np.array(original, copy=True)
            segments[..., 0] = self.center + factor * (segments[..., 0] - self.center)
            collection.set_segments(segments)
        self.width = width


def apply_legend_visibility(axes, visible, plot_id):
    legend = axes.get_legend()
    if legend is not None:
        legend.set_visible(visible)
    if plot_id in STATIC_LEGEND_PADDING:
        axes.set_title(axes.get_title(), pad=STATIC_LEGEND_PADDING[plot_id] if visible else 6)


def axis_float(value) -> float | None:
    """Convert a number for plotting, omitting nonfinite values and underflow to zero."""
    try:
        number = float(value)
    except (OverflowError, ValueError):
        return None
    return number if math.isfinite(number) and (value == 0 or number != 0) else None


def capacity_segments(axes, index, satisfied, underprovisioned, color, *, first_run=False):
    first = axes.add_patch(AdaptiveBar(index, 0, float(satisfied), facecolor=color,
                           edgecolor=color, linewidth=0.0,
                           label="Satisfied requested" if first_run else "_nolegend_"))
    second = axes.add_patch(AdaptiveBar(index, float(satisfied), float(underprovisioned),
                            facecolor="none", hatch="//", edgecolor=color, linewidth=0.8,
                            linestyle="-", label="Underprovisioned" if first_run else "_nolegend_"))
    return first, second


def capacity_axes(axes, unit, run_count, presentation=None):
    from monet_gui.plot_presentation_config import resolve_presentation
    presentation = presentation or resolve_presentation('demand_capacity_tbps' if unit=='Tbps' else 'demand_capacity_percent')
    apply_presentation(axes,presentation)
    axes.set_title(axes.get_title(),pad=38)
    axes.autoscale_view()
    axes.set_xlim(.45, run_count + .55)
    axes.set_ylim(0, 100 if unit == "%" else None)
    labels=presentation.legend_labels if presentation else ('Satisfied requested','Underprovisioned')
    axes.legend(handles=[Patch(facecolor=SATISFIED_COLOR, linewidth=0, label=labels[0]),
                 Patch(facecolor="none", edgecolor=SATISFIED_COLOR, hatch="//",
                   linewidth=0.8, label=labels[1])],
            loc="lower center", bbox_to_anchor=(0.5, 1.01),
            ncol=2, fontsize="small", frameon=False)
    axes.grid(axis="y", color="#dce4eb", linewidth=0.7)
    axes.set_axisbelow(True)



def link_boxes(axes, datasets, *, positions=None):
    default_positions = positions is None
    positions = range(1, len(datasets) + 1) if default_positions else positions
    artists = axes.boxplot(datasets, positions=positions, widths=0.55, whis=1.5,
                           showfliers=True, patch_artist=True, manage_ticks=False)
    for index, position in enumerate(positions):
        axes.add_artist(_AdaptiveDistributionWidth(
            position, .55, paths=[artists['boxes'][index].get_path()],
            lines=[artists['medians'][index], *artists['caps'][2 * index:2 * index + 2]]))
    if default_positions:
        axes.set_xlim(.45, len(datasets) + .55)
    return artists


def style_link_box(artists, index, color):
    box = artists["boxes"][index]
    box.set_facecolor(color)
    box.set_edgecolor(color)
    box.set_alpha(0.55)
    artists["medians"][index].set_color("#1d3145")
    for artist in (artists["whiskers"][2 * index:2 * index + 2]
           + artists["caps"][2 * index:2 * index + 2]):
        artist.set_color(color)
    flier = artists["fliers"][index]
    flier.set_markerfacecolor(color)
    flier.set_markeredgecolor(color)


def violin_fallback(numbers):
    return len(numbers) < 2 or max(numbers) - min(numbers) <= 1e-10 * max(1.0, max(map(abs, numbers)))


def gsnr_violin(axes, numbers, index, fallback):
    if not fallback:
        try:
            artists = axes.violinplot([numbers], positions=[index], widths=0.7,
                                      showmedians=True, showextrema=True)
            axes.add_artist(_AdaptiveDistributionWidth(
                index, .7, paths=[path for body in artists['bodies'] for path in body.get_paths()],
                collections=[artists[part] for part in ('cmedians', 'cmins', 'cmaxes')]))
            return artists, False
        except (ArithmeticError, ValueError, LinAlgError):
            pass
    return axes.scatter([index], [median(numbers)], marker="D", s=44, zorder=3), True


def style_violin(artist, color):
    if isinstance(artist, dict):
        for body in artist["bodies"]:
            body.set_facecolor(color)
            body.set_edgecolor(color)
            body.set_alpha(0.55)
        for part in ("cmedians", "cmins", "cmaxes", "cbars"):
            artist[part].set_color(color)
    else:
        artist.set_facecolor(color)
        artist.set_edgecolor(color)


from matplotlib.patheffects import AbstractPathEffect
from matplotlib.text import Text
from matplotlib.transforms import Bbox
from matplotlib.ticker import MaxNLocator, StrMethodFormatter

CATEGORY_COLORS = ("#4477aa", "#228877", "#cc7722", "#8866aa")
CATEGORY_COUNT_COLORS = ("#ffffff", "#000000", "#000000", "#ffffff")


def demand_difference_background(axes):
    """Decorate the current view without adding data limits or draw callbacks."""
    axes.add_artist(_DemandDifferenceBackground(axes))


class _DemandDifferenceBackground(Artist):
    zorder = 0.25

    def __init__(self, axes):
        super().__init__()
        self.bands = {sign: Rectangle((0, 0), 1, 0, facecolor=color, edgecolor="none",
                                     transform=axes.transAxes)
                      for sign, color in ((1, "#eaf7ea"), (-1, "#fcecec"))}
        self.zero = Line2D([0, 1], [0, 0], color="#546672", linestyle="--",
                           linewidth=1.1, transform=axes.transAxes)
        self.labels = {sign: Text(text=label, color=color, fontsize=8, ha="right", va="center",
                                  transform=axes.transAxes)
                       for sign, label, color in ((1, "Overprovisioned", "#345a43"),
                                                  (-1, "Underprovisioned", "#75494e"),
                                                  (0, "Exact provisioning", "#394c59"))}
        for artist in (*self.bands.values(), self.zero, *self.labels.values()):
            artist.set_figure(axes.figure)

    def draw(self, renderer):
        axes = self.axes
        low, high = sorted(axes.get_ylim())
        # Map only in-range coordinates so a zero outside the view need not be transformed.
        origin = min(high, max(low, 0))
        bounds = axes.bbox
        if bounds.width <= 0 or bounds.height <= 0:
            return
        zero_y = (axes.get_yaxis_transform().transform((0, origin))[1] - bounds.y0) / bounds.height
        zero_y = min(1, max(0, zero_y))
        regions = {1: (zero_y, 1), -1: (0, zero_y)}
        if axes.yaxis_inverted():
            regions = {1: (0, zero_y), -1: (zero_y, 1)}
        for sign, (bottom, top) in regions.items():
            band = self.bands[sign]
            band.set_bounds(0, bottom, 1, top - bottom)
            band.set_visible(top > bottom)
            band.draw(renderer)
        self.zero.set_visible(low <= 0 <= high)
        self.zero.set_ydata([zero_y, zero_y])
        self.zero.draw(renderer)

        inset = renderer.points_to_pixels(5)
        dy = inset / bounds.height
        boxes = [patch.get_window_extent(renderer) for patch in axes.patches if patch.get_visible()]
        marks = [line.get_window_extent(renderer) for line in axes.lines if line.get_visible()]
        obstacles = [*boxes, *(box for box in marks if all(math.isfinite(value) for value in box.extents))]
        right_edges = [bounds.x1 - inset, *sorted({box.x0 - inset for box in boxes
                                                  if bounds.x0 < box.x0 < bounds.x1}, reverse=True)]
        occupied = []
        targets = {sign: ((bottom + top) / 2,) if top - bottom < 6 * dy else
                   ((top - 2 * dy,) if (sign > 0) != axes.yaxis_inverted() else (bottom + 2 * dy,))
                   for sign, (bottom, top) in regions.items()}
        targets[0] = (zero_y + 2 * dy, zero_y - 2 * dy) if self.zero.get_visible() else ()
        for sign, label in self.labels.items():
            label.set_visible(False)
            bottom, top = regions.get(sign, (0, 1))
            for y, right in ((y, right) for y in targets[sign] for right in right_edges):
                x = (right - bounds.x0) / bounds.width
                label.set_position((x, y))
                label.set_visible(True)
                box = label.get_window_extent(renderer)
                if (bounds.x0 + inset <= box.x0 and bounds.y0 + bottom * bounds.height <= box.y0
                        and box.y1 <= bounds.y0 + top * bounds.height
                        and not any(box.padded(inset / 2).overlaps(other) for other in (*occupied, *obstacles))):
                    label.draw(renderer)
                    occupied.append(box)
                    break
                label.set_visible(False)


class _SegmentGap(AbstractPathEffect):
    """Clip painting in display space; retained rectangles stay scientifically exact."""

    def __init__(self, axes, lower, upper):
        self.axes, self.lower, self.upper = axes, lower, upper

    def draw_path(self, renderer, gc, tpath, affine, rgbFace=None):
        bounds = tpath.get_extents(affine)
        inset = min(renderer.points_to_pixels(0.6), bounds.height / 4)
        clip = Bbox.intersection(self.axes.bbox, Bbox.from_extents(
            bounds.x0, bounds.y0 + (inset if self.lower else 0),
            bounds.x1, bounds.y1 - (inset if self.upper else 0)))
        if clip is None:
            return
        clipped = renderer.new_gc()
        clipped.copy_properties(gc)
        clipped.set_clip_rectangle(clip)
        renderer.draw_path(clipped, tpath, affine, rgbFace)
        clipped.restore()


class _SegmentCount(Text):
    """Fit cached count text before painting, on every resize or navigation draw."""

    def __init__(self, bar, count, color):
        super().__init__(bar.get_x() + bar.get_width()/2,
                         bar.get_y() + bar.get_height()/2, str(count),
                         color=color, ha="center", va="center", fontsize="small",
                         clip_on=True, zorder=4)
        self.bar = bar

    def fits(self, renderer):
        region = Bbox.intersection(self.bar.get_window_extent(renderer), self.axes.bbox)
        if region is None:
            return False
        text = self.get_window_extent(renderer)
        margin = renderer.points_to_pixels(2)
        return (region.x0 + margin <= text.x0 and text.x1 <= region.x1 - margin
                and region.y0 + margin <= text.y0 and text.y1 <= region.y1 - margin)

    def draw(self, renderer):
        if self.fits(renderer):
            super().draw(renderer)


class _IntegerCountLocator(MaxNLocator):
    """Use the current axis height, retaining integers even in sub-count zooms."""

    def __init__(self):
        super().__init__(nbins="auto", integer=True)

    def tick_values(self, vmin, vmax):
        ticks = super().tick_values(vmin, vmax)
        # MaxNLocator may relax integer=True if a zoom contains too few
        # integers. An empty integer interval must not acquire fractional counts.
        return ticks[[float(tick).is_integer() for tick in ticks]]




def bitrate_segments(axes, index, categories):
    labels = []
    bottom = 0
    bars = []
    positive = [i for i, count in enumerate(categories) if count > 0]
    for category, count in enumerate(categories):
        bar = axes.add_patch(AdaptiveBar(index, bottom, count,
                             facecolor=CATEGORY_COLORS[category], edgecolor="none", linewidth=0,
                             label=BITRATE_INTERVAL_LABELS[category] if index == 1 else "_nolegend_"))
        if count > 0:
            bar.set_path_effects([_SegmentGap(axes, category != positive[0],
                       category != positive[-1])])
            text = _SegmentCount(bar, count, CATEGORY_COUNT_COLORS[category])
            axes.add_artist(text)
            labels.append(text)
        bars.append(bar)
        bottom += count
    return tuple(bars), labels


def bitrate_axes(axes, run_count, max_total, presentation=None):
    from monet_gui.plot_presentation_config import resolve_presentation
    presentation = presentation or resolve_presentation('lightpath_bitrate_groups')
    apply_presentation(axes, presentation)
    axes.set_title(axes.get_title(), pad=50)
    axes.yaxis.set_major_locator(_IntegerCountLocator())
    axes.yaxis.set_major_formatter(StrMethodFormatter("{x:.0f}"))
    axes.set_xlim(0.45, run_count + 0.55)
    axes.set_ylim(0, max(1, max_total * 1.12))
    axes.set_xticks(range(1, run_count + 1))
    axes.legend(handles=[Patch(facecolor=color, edgecolor="none", label=label)
                 for color, label in zip(CATEGORY_COLORS, presentation.legend_labels, strict=True)],
            loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=4,
            fontsize="small", frameon=False)
    axes.grid(axis="y", color="#dce4eb", linewidth=0.7)
    axes.set_axisbelow(True)


def bitrate_total(axes, index, total):
    marker = None
    if total == 0:
        marker = axes.scatter(
            [index], [0], marker="D", s=35, zorder=4)
        axes.annotate(str(total), (index, 0), xytext=(0, 3),
              textcoords="offset points", ha="center", va="bottom",
              fontsize="small", color="black")
    else:
        axes.text(index, total, str(total), ha="center", va="bottom",
          fontsize="small", color="black")
    return marker




PLOT_DEFINITIONS = {
    "lightpath_length": ("Path Length Distribution", "Route length (km)", "path_length", "box"),
    "lightpath_gsnr": ("GSNR Distribution", "GSNR (dB)", "gsnr", "violin"),
    "lightpath_margin": ("Operational GSNR Margin Distribution", "Operational GSNR margin (dB)",
                         "operational_margin", "violin"),
    "lightpath_efficiency": ("Allocated Spectrum Efficiency Distribution",
                             "Allocated Spectrum Efficiency (bit/s/Hz)", "spectrum_efficiency", "box"),
}



def style_lightpath_box(artist, color):
    artist["boxes"][0].set_facecolor(color)
    artist["boxes"][0].set_edgecolor(color)
    artist["boxes"][0].set_alpha(0.55)
    artist["medians"][0].set_color("#1d3145")
    for part in ("whiskers", "caps", "fliers"):
        for line in artist[part]:
            line.set_color(color)
    for flier in artist["fliers"]:
        flier.set_markeredgecolor(color)


def apply_presentation(axes, presentation):
    """Supported labels/options only; never change data or unit magnitudes."""
    if presentation.figure_title is not None:axes.title.set_text(presentation.figure_title)
    if presentation.x_label is not None:axes.set_xlabel(presentation.x_label)
    if presentation.y_label is not None:axes.set_ylabel(presentation.y_label)
    axes.grid(presentation.show_grid, axis='y')
    if isinstance(presentation.legend_labels,tuple) and axes.get_legend() is not None:
        texts=axes.get_legend().get_texts()
        if len(texts)==len(presentation.legend_labels):
            for text,label in zip(texts,presentation.legend_labels,strict=True):text.set_text(label)
