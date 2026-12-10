"""Deterministic display colors shared by the Network and Floating Legend.

Sequential scales use the verified Cividis table in cividis.py or sampled
Matplotlib colormaps. The light-to-dark ramps start above their palest shades
so their first colors have at least 3:1 contrast on white.
The signed scale uses a blue/neutral/orange diverging design: equal distances
from zero use equal interpolation distances toward the two endpoint hues. The
blue and orange endpoints are from ColorBrewer's RdBu and PuOr schemes,
respectively (https://colorbrewer2.org/); the darker neutral is adapted for
small marks on MONet's white canvas. This is an application palette, not a
verbatim ColorBrewer scheme.
"""

from dataclasses import dataclass
from decimal import Context, Decimal, ROUND_FLOOR, ROUND_HALF_EVEN, localcontext
from functools import cache

from monet_gui.application.network_metrics import NormalizedMetric
from monet_gui.ui.cividis import ABOVE_RANGE_COLOR, BELOW_RANGE_COLOR, CIVIDIS, cividis_color


NEUTRAL_COLOR = "#909090"  # Valid zero/equality; missing is dashed or hollow.
MISSING_COLOR = "#78858d"
NEGATIVE_COLOR = "#2166ac"
POSITIVE_COLOR = "#b35806"
ZERO_SPREAD_NOTE = "Zero spread uses the first palette color."


@dataclass(frozen=True)
class SequentialPalette:
    colormap: str
    start: float
    below: tuple[str, str]
    above: tuple[str, str]


_VIOLET = ("purple", BELOW_RANGE_COLOR)
_ORANGE = ("orange", ABOVE_RANGE_COLOR)
_TEAL = ("teal", "#00786e")
SEQUENTIAL_PALETTES = {
    "Cividis": SequentialPalette("cividis", 0, _VIOLET, _ORANGE),
    "Viridis": SequentialPalette("viridis", 0, ("magenta", "#b83280"), ("red", "#b32323")),
    "Inferno": SequentialPalette("inferno", 0, ("blue", "#2166ac"), ("green", "#187644")),
    "Oranges": SequentialPalette("Oranges", 0.65, _VIOLET, _TEAL),
    "Reds": SequentialPalette("Reds", 0.55, _VIOLET, _TEAL),
    "Blues": SequentialPalette("Blues", 0.60, _VIOLET, _ORANGE),
    "YlOrRd": SequentialPalette("YlOrRd", 0.60, _VIOLET, _TEAL),
}
DEFAULT_PALETTES = {"single": "Oranges", "multi": "Cividis"}


@cache
def _sequential_samples(palette: str) -> tuple[str, ...]:
    if palette == "Cividis":
        return CIVIDIS
    from matplotlib import colormaps
    from matplotlib.colors import to_hex

    style = SEQUENTIAL_PALETTES[palette]
    start = style.start
    colormap = colormaps[style.colormap]
    return tuple(to_hex(colormap(start + (1 - start) * index / 255)) for index in range(256))


def _blend(start: str, end: str, fraction: Decimal) -> str:
    fraction = max(Decimal(0), min(Decimal(1), fraction))
    channels = []
    for offset in (1, 3, 5):
        a, b = int(start[offset:offset + 2], 16), int(end[offset:offset + 2], 16)
        channel = Decimal(a) + (Decimal(b - a) * fraction)
        channels.append(int(channel.quantize(Decimal(1), rounding=ROUND_HALF_EVEN)))
    return "#" + "".join(f"{channel:02x}" for channel in channels)


def signed_color(position: Decimal) -> str:
    """Map a signed fixed-reference fraction in [-1, 1]; saturate beyond it."""
    if not position.is_finite():
        raise ValueError("Signed color requires a finite position.")
    if position == 0:
        return NEUTRAL_COLOR
    return (_blend(NEUTRAL_COLOR, NEGATIVE_COLOR, -position) if position < 0 else
            _blend(NEUTRAL_COLOR, POSITIVE_COLOR, position))


def metric_color(mode: str, value: NormalizedMetric, palette: str | None = None) -> str | None:
    """Return a display color, or None for a missing/invalid numeric cell."""
    if value.status == "invalid" or value.position is None:
        return None
    if mode in DEFAULT_PALETTES:
        palette = palette or DEFAULT_PALETTES[mode]
        style = SEQUENTIAL_PALETTES[palette]
        if value.status == "below_range":
            return style.below[1]
        if value.status == "above_range":
            return style.above[1]
        if palette == "Cividis":
            return cividis_color(value.position)
        with localcontext(Context(prec=32, rounding=ROUND_FLOOR)):
            index = min(int(value.position * 256), 255)
        return _sequential_samples(palette)[index]
    if mode == "compare":
        # normalize_metric retains the exact delta sign and its absolute
        # fixed-reference position. Physical arrow direction is independent.
        return signed_color(value.position * value.sign)
    raise ValueError(f"Unsupported color mode: {mode!r}")


def ramp_colors(mode: str, palette: str | None = None) -> tuple[str, ...]:
    """Sample the exact renderer lookup for a fixed-reference legend ramp."""
    if mode in DEFAULT_PALETTES:
        return _sequential_samples(palette or DEFAULT_PALETTES[mode])
    if mode == "compare":
        return tuple(signed_color(Decimal(index - 128) / 128) for index in range(257))
    return ()
