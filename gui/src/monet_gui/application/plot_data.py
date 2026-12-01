"""Verified directional-link utilization values shared by bar and box plots."""

import math
from dataclasses import dataclass
from decimal import Decimal

from monet_gui.application.network_metrics import decimal_value
from monet_gui.application.network_results import NetworkResults
from monet_gui.application.saved_runs import SavedRun
from monet_gui.backend_contract import BackendContract


@dataclass(frozen=True)
class LinkUtilizationSeries:
    run: SavedRun
    # A missing or invalid cell is absent, never a fabricated zero.
    values: dict[int, Decimal]
    raw_values: dict[int, str]

    @property
    def observations(self) -> tuple[Decimal, ...]:
        """One valid reported percentage per directional link, in link-ID order."""
        return tuple(self.values[link_id] for link_id in sorted(self.values))


@dataclass(frozen=True)
class LinkUtilizationPlotData:
    period: int | None
    link_ids: tuple[int, ...]
    series: tuple[LinkUtilizationSeries, ...]
    excluded: tuple[tuple[SavedRun, str], ...] = ()
    message: str = ""


def link_utilization_definition(contract: BackendContract) -> dict:
    """Accept only the supported link distribution binding."""
    plot = next((item for item in contract.plots if item["id"] == "link_utilization_box"), None)
    expected = {"type": "box", "source": "links", "x": "link_id",
                "y": "utilization_pct", "unit": "%", "compare": "by_run"}
    if plot is None or any(plot.get(key) != value for key, value in expected.items()):
        raise ValueError("The link utilization plot is not bound to the verified links.csv metric.")
    return plot


class LinkUtilizationData:
    """Read one common positive period from compatible saved runs."""

    def __init__(self, results: NetworkResults, contract: BackendContract):
        self.results = results
        self.definition = link_utilization_definition(contract)

    def select(self, runs: tuple[SavedRun, ...]) -> LinkUtilizationPlotData:
        if not runs:
            return LinkUtilizationPlotData(None, (), (), message="No simulations loaded. Add a saved run below.")
        selected = self.results.select(runs)
        if selected.period is None:
            return LinkUtilizationPlotData(None, (), (), selected.excluded,
                                           selected.message or "No common positive report period.")

        series = []
        all_ids: set[int] = set()
        for run, data in selected.runs:
            values: dict[int, Decimal] = {}
            raw_values: dict[int, str] = {}
            for (period, link_id), row in data.links.items():
                if period != selected.period:
                    continue
                raw = row["utilization_pct"]
                value = decimal_value(raw)
                if value is None or value < 0:
                    continue
                # Matplotlib plots binary floats. Retain the exact Decimal for
                # labels, and omit values its finite axis cannot represent.
                try:
                    axis_value = float(value)
                except (OverflowError, ValueError):
                    continue
                if not math.isfinite(axis_value) or (value != 0 and axis_value == 0):
                    continue
                values[link_id] = value
                raw_values[link_id] = data.raw_cell("links", period, link_id, "utilization_pct")
            all_ids.update(link_id for period, link_id in data.links if period == selected.period)
            series.append(LinkUtilizationSeries(run, values, raw_values))

        link_ids = tuple(sorted(all_ids))
        if not link_ids:
            message = f"No link records at report period {selected.period}."
        elif not any(item.values for item in series):
            message = f"No valid link utilization values at report period {selected.period}."
        else:
            message = ""
        return LinkUtilizationPlotData(selected.period, link_ids, tuple(series),
                                       selected.excluded, message)
