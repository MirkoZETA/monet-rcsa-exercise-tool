"""Presentation of existing vertical, unnotched Matplotlib box artists.

No observations, statistics calculation, run model, or tooltip lifetime lives here.
"""

from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class RenderedBoxSummary:
    q1: float
    median: float
    q3: float
    lower_whisker: float
    upper_whisker: float

    def lines(self, unit="%"):
        # Six significant digits describe the rendered float without binary
        # representation noise. Underlying artists/data are never rounded.
        suffix = unit if unit == "%" else f" {unit}"
        return (f"Q1: {self.q1:.6g}{suffix} · Median (Q2): {self.median:.6g}{suffix} · Q3: {self.q3:.6g}{suffix}",
                f"Lower whisker: {self.lower_whisker:.6g}{suffix} · Upper whisker: {self.upper_whisker:.6g}{suffix}")


def rendered_box_summary(artists, index):
    """Read Q1/Q3, median and *outer* whisker endpoints, never observations.

    Only the current vertical, rectangular artist structure is supported. An
    unsupported/nonfinite structure supplies no invented statistical summary.
    """
    try:
        box = artists['boxes'][index]
        vertices = box.get_patch_transform().transform(box.get_path().vertices)
        if len(vertices) not in (5, 6) or any(len(point) != 2 for point in vertices):
            return None
        left, q1 = vertices[0]
        right, q3 = vertices[2]
        if (not left < right or tuple(vertices[1]) != (right, q1)
                or tuple(vertices[3]) != (left, q3) or tuple(vertices[4]) != (left, q1)):
            return None
        median = artists['medians'][index].get_ydata()
        whiskers = [line.get_ydata() for line in artists['whiskers'][2*index:2*index+2]]
        caps = [line.get_ydata() for line in artists['caps'][2*index:2*index+2]]
        if (len(median) != 2 or median[0] != median[1] or len(whiskers) != 2 or len(caps) != 2
                or any(len(values) != 2 for values in whiskers + caps)):
            return None
        lower, upper = whiskers[0][1], whiskers[1][1]
        if (whiskers[0][0] != q1 or whiskers[1][0] != q3
                or any(value != lower for value in caps[0])
                or any(value != upper for value in caps[1])):
            return None
        values = tuple(map(float, (q1, median[0], q3, lower, upper)))
        if not all(map(isfinite, values)) or not lower <= q1 <= median[0] <= q3 <= upper:
            return None
        return RenderedBoxSummary(*values)
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def box_summary_hit(artists, index, event):
    """Filled box or existing median/whisker/cap line, clipped to its x span.

    Lines use Matplotlib's existing pixel hit tolerance; the disjoint box x span
    prevents that tolerance from selecting a neighboring simulation. Fliers,
    gridlines, annotations, unrelated patches and empty run columns are ignored.
    """
    box = artists['boxes'][index]
    if not box.get_visible():
        return False
    vertices = box.get_patch_transform().transform(box.get_path().vertices)
    if not vertices[0][0] <= event.xdata <= vertices[2][0]:
        return False
    targets = ([box, artists['medians'][index]]
               + artists['whiskers'][2*index:2*index+2]
               + artists['caps'][2*index:2*index+2])
    return any(artist.get_visible() and artist.contains(event)[0] for artist in targets)


def statistical_details(artists, identities, *, metric="utilization", unit="%", entities="links or fibers",
                        include_definition=True):
    """Supplement existing Details once per normal render/appearance refresh."""
    lines = [f'Rendered {metric} summaries ({unit}; approximately six significant digits). '
             'Quartiles and medians may be interpolated; whiskers are not absolute '
             f'observed minima/maxima. Summaries do not identify individual {entities}.'] if include_definition else []
    for index, identity in enumerate(identities):
        summary = rendered_box_summary(artists, index)
        lines.append(f'{identity}: ' + ('; '.join(summary.lines(unit)) if summary is not None
                                      else 'Summary unavailable for unsupported rendered geometry.'))
    return '\n'.join(lines)
