"""Scientific drawing primitives shared by live panels and detached figures; no Qt."""
from statistics import median
from numpy.linalg import LinAlgError
from matplotlib.patches import Patch
from monet_gui.ui.scientific_explanations import BITRATE_INTERVAL_LABELS

SATISFIED_COLOR = "#b6c5cf"


def capacity_segments(axes, index, satisfied, underprovisioned, color, *, first_run=False):
    first = axes.bar(index, float(satisfied), width=0.62, color=color,
             edgecolor=color, linewidth=0.0,
             label="Satisfied requested" if first_run else "_nolegend_")[0]
    second = axes.bar(index, float(underprovisioned), bottom=float(satisfied),
              width=0.62, facecolor="none", hatch="//",
              edgecolor=color, linewidth=0.8, linestyle="-",
              label="Underprovisioned" if first_run else "_nolegend_")[0]
    return first, second


def capacity_axes(axes, unit, presentation=None):
    from monet_gui.plot_presentation_config import resolve_presentation
    presentation = presentation or resolve_presentation('demand_capacity_tbps' if unit=='Tbps' else 'demand_capacity_percent')
    apply_presentation(axes,presentation)
    axes.set_title(axes.get_title(),pad=38)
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
    return axes.boxplot(datasets, positions=range(1, len(datasets) + 1) if positions is None else positions,
                       widths=0.55, whis=1.5, showfliers=True,
                       patch_artist=True, manage_ticks=False)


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
            return axes.violinplot([numbers], positions=[index], widths=0.7,
                                   showmedians=True, showextrema=True), False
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

CATEGORY_COLORS = ("#307aa3", "#25638d", "#194b70", "#0b2f4b")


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

    def __init__(self, bar, count):
        super().__init__(bar.get_x() + bar.get_width()/2,
                         bar.get_y() + bar.get_height()/2, str(count),
                         color="white", ha="center", va="center", fontsize="small",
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
        bar = axes.bar(index, count, bottom=bottom, width=0.62,
               color=CATEGORY_COLORS[category], edgecolor="none",
               linewidth=0,
               label=BITRATE_INTERVAL_LABELS[category] if index == 1 else "_nolegend_")[0]
        if count > 0:
            bar.set_path_effects([_SegmentGap(axes, category != positive[0],
                       category != positive[-1])])
            text = _SegmentCount(bar, count)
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
