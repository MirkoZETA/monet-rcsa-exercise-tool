"""Verified numeric metrics, display normalization, and exact reported differences."""

import math
from dataclasses import dataclass
from decimal import Context, Decimal, DecimalException, MAX_EMAX, MIN_EMIN, ROUND_HALF_EVEN, localcontext
from pathlib import Path
from typing import Literal

from monet_gui.application.network_results import RunNetworkData
from monet_gui.application.saved_runs import SavedRun


@dataclass(frozen=True)
class MapMetric:
    field: str
    label: str
    element: str
    unit: str
    # Application display references, not scientific or backend limits.
    reference_minimum: Decimal
    reference_maximum: Decimal

    @property
    def title(self):
        return f"{self.label} ({self.unit})"

    @property
    def difference_unit(self):
        return "pp" if self.unit == "%" else self.unit


MAP_METRICS = (
    MapMetric("utilization_pct", "Link utilization", "link", "%", Decimal(0), Decimal(100)),
    MapMetric("average_utilization_pct", "Average link utilization", "link", "%", Decimal(0), Decimal(100)),
    MapMetric("num_active_fibers", "Active fibers", "link", "count", Decimal(0), Decimal(4)),
    MapMetric("trx_count", "Transceiver count", "node", "count", Decimal(0), Decimal(500)),
    MapMetric("wss_count", "WSS count", "node", "count", Decimal(0), Decimal(16)),
    MapMetric("mux_demux_count", "Mux/demux count", "node", "count", Decimal(0), Decimal(16)),
)


@dataclass(frozen=True)
class NormalizedMetric:
    """A display position with the original finite value and explicit range status."""

    value: Decimal | None
    position: Decimal | None
    sign: int | None
    status: Literal["in_range", "below_range", "above_range", "invalid"]


def normalize_metric(metric: MapMetric, value: str | int | float | Decimal | None, *,
                     kind: Literal["absolute", "difference", "spread"] = "absolute") -> NormalizedMetric:
    """Normalize against fixed references, independently of runs and global context.

    Absolute: (value - minimum) / (maximum - minimum).
    Difference: abs(delta) / (maximum - minimum); value/sign retain the delta.
    Spread: spread / (maximum - minimum); negative spreads are invalid.

    Positions are unclamped Decimals calculated to 28 significant digits using
    ROUND_HALF_EVEN. Finite source values retain their full precision. Floats
    are read through their decimal string, rather than their binary expansion.
    Missing, malformed, non-finite and unsupported inputs return invalid with
    no position. Bad kinds or reference definitions are programmer errors.
    """
    if kind not in ("absolute", "difference", "spread"):
        raise ValueError(f"Unsupported normalization kind: {kind!r}")
    low, high = metric.reference_minimum, metric.reference_maximum
    if not low.is_finite() or not high.is_finite() or low >= high:
        raise ValueError("Display references must be finite with minimum < maximum.")
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return NormalizedMetric(None, None, None, "invalid")
    # This new API accepts numeric inputs as well as raw report strings; the
    # existing report/difference readers retain their current behavior.
    context = Context(prec=28, rounding=ROUND_HALF_EVEN, Emin=MIN_EMIN, Emax=MAX_EMAX)
    try:
        number = Decimal(str(value), context=context)
    except (DecimalException, ValueError):
        return NormalizedMetric(None, None, None, "invalid")
    if not number.is_finite():
        return NormalizedMetric(None, None, None, "invalid")
    sign = 1 if number > 0 else -1 if number < 0 else 0
    if kind == "spread" and sign < 0:
        return NormalizedMetric(number, None, sign, "invalid")
    try:
        # A fresh context makes precision, rounding and traps independent of
        # callers. This affects display positions only, never scientific values.
        with localcontext(context):
            width = high - low
            magnitude = number.copy_abs() if kind == "difference" else number
            minimum, maximum = (low, high) if kind == "absolute" else (Decimal(0), width)
            status = ("below_range" if magnitude < minimum else
                      "above_range" if magnitude > maximum else "in_range")
            position = (magnitude - minimum) / width
    except DecimalException:
        return NormalizedMetric(number, None, sign, "invalid")
    return NormalizedMetric(number, position, sign, status)


def numeric_values(data: RunNetworkData, period: int, metric: MapMetric) -> dict[int, float]:
    """Return finite numeric cells by stable ID; missing/invalid cells stay absent."""
    records = data.links if metric.element == "link" else data.nodes
    values = {}
    for (row_period, identifier), row in records.items():
        if row_period != period:
            continue
        try:
            value = float(row[metric.field])
        except (ValueError, OverflowError):
            continue
        if math.isfinite(value):
            values[identifier] = value
    return values


def magnitude_fraction(value: float, minimum: float, maximum: float) -> float:
    """Normalize for color only, without assumed domain ranges or thresholds."""
    if minimum == maximum:
        return 0.5
    # Scale first so subtraction cannot overflow for large finite values.
    scale = max(abs(minimum), abs(maximum))
    return (value / scale - minimum / scale) / (maximum / scale - minimum / scale)


def value_text(value: float) -> str:
    text = str(value)
    return text[:-2] if text.endswith(".0") else text


def decimal_value(raw: str | Decimal | int | float | None) -> Decimal | None:
    """Read a finite reported decimal without converting through binary floats."""
    if raw is None:
        return None
    try:
        value = raw if isinstance(raw, Decimal) else Decimal(raw)
    except DecimalException:
        return None
    return value if value.is_finite() else None


def decimal_difference(baseline: str | Decimal | int | None, target: str | Decimal | int | None) -> Decimal | None:
    """Exact Target minus Baseline for finite reported numeric cells."""
    base, other = decimal_value(baseline), decimal_value(target)
    if base is None or other is None:
        return None
    try:
        with localcontext() as context:
            # Include all input decimal places and a carry digit, even for large counts.
            places = min(base.as_tuple().exponent, other.as_tuple().exponent)
            context.prec = max(28, max(base.adjusted(), other.adjusted()) - places + 2)
            return other - base
    except (DecimalException, ValueError, OverflowError):
        return None


def difference_text(field: str, baseline: str | None, target: str | None) -> str:
    """Inspector text: signed numeric deltas or exact categorical agreement."""
    if baseline is None or target is None:
        return "Missing record"
    if field == "operational_state":
        if any(value.strip().upper() in ("", "-", "N/A") for value in (baseline, target)):
            return "Missing/invalid state"
        return "Same" if baseline == target else "Different"
    metric = next((metric for metric in MAP_METRICS if metric.field == field), None)
    if metric is None:
        return "Not comparable"
    delta = decimal_difference(baseline, target)
    if delta is None:
        return "Missing/invalid numeric value"
    text = "0" if delta == 0 else format(delta, "+f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return f"{text} {metric.difference_unit}"


def metric_differences(baseline: RunNetworkData, target: RunNetworkData,
                       period: int, metric: MapMetric) -> dict[int, Decimal]:
    """Join equivalent numeric cells by period and ID; absent values stay absent."""
    if period <= 0:
        raise ValueError("A positive report period is required for comparison.")
    base_rows = baseline.links if metric.element == "link" else baseline.nodes
    target_rows = target.links if metric.element == "link" else target.nodes
    differences = {}
    for (row_period, identifier), base in base_rows.items():
        if row_period != period:
            continue
        other = target_rows.get((period, identifier))
        if other is not None:
            delta = decimal_difference(base[metric.field], other[metric.field])
            if delta is not None:
                differences[identifier] = delta
    return differences


@dataclass(frozen=True)
class MetricSpread:
    """Reported extrema and their run identities; spread requires two valid cells."""

    minimum: Decimal | None = None
    maximum: Decimal | None = None
    spread: Decimal | None = None
    maximum_runs: tuple[Path, ...] = ()
    valid_count: int = 0


def metric_spreads(runs: tuple[tuple[SavedRun, RunNetworkData], ...], period: int,
                   metric: MapMetric) -> dict[int, MetricSpread]:
    """Summarize finite values by period/ID, retaining tied maxima in run order.

    The caller supplies compatible, distinct runs selected by NetworkResults.
    Invalid cells and missing records never contribute a zero or a valid count.
    """
    if period <= 0:
        raise ValueError("A positive report period is required for spread calculations.")
    values = {}
    for run, data in runs:
        records = data.links if metric.element == "link" else data.nodes
        for (row_period, identifier), row in records.items():
            if row_period != period:
                continue
            cells = values.setdefault(identifier, [])
            value = decimal_value(row[metric.field])
            if value is not None:
                cells.append((run.directory, value))
    summaries = {}
    for identifier, cells in values.items():
        if not cells:
            summaries[identifier] = MetricSpread()
            continue
        minimum = min(value for _, value in cells)
        maximum = max(value for _, value in cells)
        spread = decimal_difference(str(minimum), str(maximum)) if len(cells) >= 2 else None
        summaries[identifier] = MetricSpread(
            minimum, maximum, spread,
            tuple(directory for directory, value in cells if value == maximum), len(cells),
        )
    return summaries


def decimal_text(value: Decimal) -> str:
    """Plain reported precision without trailing fractional zeros or signed zero."""
    text = "0" if value == 0 else format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text
