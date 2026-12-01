"""Deterministic display colors shared by the Network and Floating Legend.

The sequential scale is the verified 256-sample Cividis table in cividis.py.
The signed scale uses a blue/neutral/orange diverging design: equal distances
from zero use equal interpolation distances toward the two endpoint hues. The
blue and orange endpoints are from ColorBrewer's RdBu and PuOr schemes,
respectively (https://colorbrewer2.org/); the darker neutral is adapted for
small marks on MONet's white canvas. This is an application palette, not a
verbatim ColorBrewer scheme. No runtime plotting dependency is required.
"""

from decimal import Decimal, ROUND_HALF_EVEN

from monet_gui.application.network_metrics import NormalizedMetric
from monet_gui.ui.cividis import ABOVE_RANGE_COLOR, BELOW_RANGE_COLOR, cividis_color


NEUTRAL_COLOR = "#909090"  # Valid zero/equality; missing is dashed or hollow.
MISSING_COLOR = "#78858d"
NEGATIVE_COLOR = "#2166ac"
POSITIVE_COLOR = "#b35806"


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


def metric_color(mode: str, value: NormalizedMetric) -> str | None:
    """Return a display color, or None for a missing/invalid numeric cell."""
    if value.status == "invalid" or value.position is None:
        return None
    if mode == "single":
        if value.status == "below_range":
            return BELOW_RANGE_COLOR
        if value.status == "above_range":
            return ABOVE_RANGE_COLOR
        return cividis_color(value.position)
    if mode == "compare":
        # normalize_metric retains the exact delta sign and its absolute
        # fixed-reference position. Physical arrow direction is independent.
        return signed_color(value.position * value.sign)
    if mode == "multi":
        if value.sign == 0:
            return NEUTRAL_COLOR
        if value.status == "above_range":
            return ABOVE_RANGE_COLOR
        return cividis_color(value.position)
    raise ValueError(f"Unsupported color mode: {mode!r}")


def ramp_colors(mode: str) -> tuple[str, ...]:
    """Sample the exact renderer lookup for a fixed-reference legend ramp."""
    if mode == "single":
        return tuple(cividis_color(Decimal(index) / 255) for index in range(256))
    if mode == "compare":
        return tuple(signed_color(Decimal(index - 128) / 128) for index in range(257))
    if mode == "multi":
        return tuple(NEUTRAL_COLOR if index == 0 else
                     cividis_color(Decimal(index) / 255) for index in range(256))
    return ()
