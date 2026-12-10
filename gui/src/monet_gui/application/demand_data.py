"""Validated directional demands and exact capacity calculations for plots."""

import re
from dataclasses import dataclass
from decimal import Context, Decimal, DecimalException, Inexact, MAX_EMAX, MIN_EMIN, ROUND_HALF_EVEN, localcontext
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from monet_gui.application.network_metrics import decimal_difference, decimal_value
from monet_gui.application.network_results import NetworkResults, RunNetworkData
from monet_gui.application.result_reader import ResultReadError
from monet_gui.application.saved_runs import SavedRun

NUMERIC_RANGE_ISSUE = "capacity arithmetic exceeded supported decimal range"


_REPORT_ROUNDING_GBPS = Decimal("0.01")
_PERCENT_CONTEXT = Context(prec=50, rounding=ROUND_HALF_EVEN)


def _exact_sum(values) -> Decimal:
    """Sum finite reported Decimals without the caller's precision rounding them."""
    values = tuple(values)
    if not values:
        return Decimal(0)
    minimum_exponent = min(value.as_tuple().exponent for value in values)
    maximum_place = max(value.adjusted() for value in values)
    try:
        with localcontext() as context:
            context.prec = max(28, maximum_place - minimum_exponent + len(str(len(values))) + 2)
            context.traps[Inexact] = True
            return sum(values, Decimal(0))
    except (DecimalException, ValueError, OverflowError) as error:
        raise ResultReadError("Demand totals exceed the supported Decimal range.") from error


def _tbps(value: Decimal) -> Decimal:
    try:
        with localcontext() as context:
            context.prec = max(28, len(value.as_tuple().digits) + 4)
            context.traps[Inexact] = True
            return value / Decimal(1000)
    except (DecimalException, ValueError, OverflowError) as error:
        raise ResultReadError("Demand capacity in Tbps exceeds the supported Decimal range.") from error


def _percentage(numerator: Decimal, denominator: Decimal) -> Decimal:
    try:
        with localcontext(_PERCENT_CONTEXT) as context:
            # Keep multiply-first rounding at the existing precision. The
            # intermediate numerator may exceed the final result's range.
            context.Emax = MAX_EMAX
            context.Emin = MIN_EMIN
            scaled = Decimal(100) * numerator
        with localcontext(_PERCENT_CONTEXT):
            percentage = scaled / denominator
    except DecimalException as error:
        raise ResultReadError("Demand percentage exceeds the supported Decimal range.") from error
    if numerator and not percentage:
        raise ResultReadError("Demand percentage exceeds the supported Decimal range.")
    return percentage


def _capacity_difference(baseline, target):
    with localcontext() as context:
        context.traps[Inexact] = True
        return decimal_difference(baseline, target)


def _nonnegative_integer(value: str, field: str, line: int) -> int:
    if type(value) is int:
        if value < 0: raise ResultReadError(f'Invalid {field}: negative identity')
        return value
    if not isinstance(value, str) or re.fullmatch(r"[0-9]+", value) is None:
        raise ResultReadError(f"demands.csv line {line}: invalid {field} {value!r}; "
                              "expected a nonnegative integer.")
    try:
        return int(value)
    except ValueError as error:
        raise ResultReadError(f"demands.csv line {line}: {field} is too large.") from error


@dataclass(frozen=True)
class DemandObservation:
    period: int
    demand_id: int
    source_id: int
    destination_id: int
    required_gbps: Decimal
    allocated_gbps: Decimal
    underprovisioned_gbps: Decimal
    satisfied_requested_gbps: Decimal
    difference_gbps: Decimal

    @property
    def difference_percent(self) -> Decimal | None:
        if self.required_gbps == 0:
            return None
        return _percentage(self.difference_gbps, self.required_gbps)


@dataclass(frozen=True)
class RejectedDemand:
    period: int
    demand_id: int
    reason: str


@dataclass(frozen=True)
class RunDemandData:
    periods: frozenset[int]
    observations: Mapping[int, tuple[DemandObservation, ...]]
    rejected: Mapping[int, tuple[RejectedDemand, ...]]


@dataclass(frozen=True)
class DemandRunSummary:
    run: SavedRun
    observations: tuple[DemandObservation, ...]
    rejected: tuple[RejectedDemand, ...]
    total_required_gbps: Decimal
    total_satisfied_gbps: Decimal
    total_underprovisioned_gbps: Decimal

    @property
    def total_required_tbps(self) -> Decimal:
        return _tbps(self.total_required_gbps)

    @property
    def total_satisfied_tbps(self) -> Decimal:
        return _tbps(self.total_satisfied_gbps)

    @property
    def total_underprovisioned_tbps(self) -> Decimal:
        return _tbps(self.total_underprovisioned_gbps)

    @property
    def capacity_percentages(self) -> tuple[Decimal, Decimal] | None:
        if self.total_required_gbps == 0:
            return None
        return (_percentage(self.total_satisfied_gbps, self.total_required_gbps),
                _percentage(self.total_underprovisioned_gbps, self.total_required_gbps))

    @property
    def differences_gbps(self) -> tuple[Decimal, ...]:
        return tuple(item.difference_gbps for item in self.observations)

    @property
    def differences_percent(self) -> tuple[Decimal, ...]:
        return tuple(value for item in self.observations
                     if (value := item.difference_percent) is not None)

    @property
    def zero_required_count(self) -> int:
        return sum(item.required_gbps == 0 for item in self.observations)


@dataclass(frozen=True)
class DemandSelection:
    period: int | None
    runs: tuple[DemandRunSummary, ...]
    excluded: tuple[tuple[SavedRun, str], ...] = ()
    message: str = ""


class DemandResults:
    """One cached read per saved run, sharing NetworkResults compatibility checks.

    The backend writer defines deficit as max(required - allocated, 0) and
    prints all three fields to 0.01 Gbps. A discrepancy of at most 0.01 Gbps
    can arise from independent rounding; larger discrepancies reject the row.
    The reported deficit is never replaced or clamped.
    """

    def __init__(self, network_results: NetworkResults):
        self.network_results = network_results
        self._cache: dict[Path, tuple[RunNetworkData, RunDemandData]] = {}

    def discard_run(self, run: SavedRun):
        self._cache.pop(run.directory, None)

    def read(self, run: SavedRun) -> RunDemandData:
        network = self.network_results.read(run)
        topology = self.network_results.topology_for(run)
        cached = self._cache.get(run.directory)
        if cached is not None and cached[0] is network:
            return cached[1]
        reader = self.network_results.reader_for(run)
        report = self.network_results.report_for(run, 'demands', {**{k:('integer','') for k in ('report_period','id','src_id','dst_id')}, **{k:('decimal','Gbps') for k in ('required_capacity_gbps','allocated_capacity_gbps','underprovisioned_capacity_gbps')}})
        rows = report.rows if report is not None else reader.read_csv('demands.csv').rows
        topology_nodes = topology.nodes
        observations: dict[int, list[DemandObservation]] = {}
        rejected: dict[int, list[RejectedDemand]] = {}
        periods: set[int] = set()
        identities: dict[int, tuple[int, int]] = {}
        pairs: dict[tuple[int, int], int] = {}
        seen_ids: set[tuple[int, int]] = set()
        seen_pairs: set[tuple[int, int, int]] = set()
        try:
            for line, row in enumerate(rows, start=2):
                period = _nonnegative_integer(row["report_period"], "report_period", line)
                identifier = _nonnegative_integer(row["id"], "id", line)
                source = _nonnegative_integer(row["src_id"], "src_id", line)
                destination = _nonnegative_integer(row["dst_id"], "dst_id", line)
                if source not in topology_nodes or destination not in topology_nodes or source == destination:
                    raise ResultReadError(f"demands.csv line {line}: incompatible directional endpoints "
                                          f"{source}→{destination}.")
                pair = source, destination
                if (period, identifier) in seen_ids or (period, source, destination) in seen_pairs:
                    raise ResultReadError(f"demands.csv line {line}: duplicate directional demand "
                                          f"ID or endpoints at period {period}.")
                if (identifier in identities and identities[identifier] != pair) or (
                        pair in pairs and pairs[pair] != identifier):
                    raise ResultReadError(f"demands.csv line {line}: inconsistent demand identity "
                                          f"for ID {identifier} and endpoints {pair}.")
                identities[identifier] = pair
                pairs[pair] = identifier
                seen_ids.add((period, identifier))
                seen_pairs.add((period, source, destination))
                periods.add(period)
                issue = self._numeric_issue(row)
                if issue is not None:
                    rejected.setdefault(period, []).append(RejectedDemand(period, identifier, issue))
                    continue
                required = decimal_value(row["required_capacity_gbps"])
                allocated = decimal_value(row["allocated_capacity_gbps"])
                underprovisioned = decimal_value(row["underprovisioned_capacity_gbps"])
                satisfied = _capacity_difference(underprovisioned, required)
                difference = _capacity_difference(required, allocated)
                if satisfied is None or difference is None:
                    rejected.setdefault(period, []).append(RejectedDemand(
                        period, identifier, NUMERIC_RANGE_ISSUE))
                    continue
                observations.setdefault(period, []).append(DemandObservation(
                    period, identifier, source, destination, required, allocated,
                    underprovisioned, satisfied, difference))
        except ResultReadError:
            self.network_results.invalidate_run(run)  # Retry corrected identities through every shared cache.
            raise
        data = RunDemandData(frozenset(periods & network.periods),
                             MappingProxyType({key: tuple(value) for key, value in observations.items()}),
                             MappingProxyType({key: tuple(value) for key, value in rejected.items()}))
        self._cache[run.directory] = (network, data)
        return data

    @staticmethod
    def _numeric_issue(row) -> str | None:
        fields = ("required_capacity_gbps", "allocated_capacity_gbps",
                  "underprovisioned_capacity_gbps")
        values = [decimal_value(row[field]) for field in fields]
        if any(value is None for value in values):
            return "missing, nonfinite, or invalid capacity value"
        required, allocated, underprovisioned = values
        if required < 0 or allocated < 0 or underprovisioned < 0:
            return "negative capacity value"
        if underprovisioned > required:
            return "underprovisioned capacity exceeds required capacity"
        expected = _capacity_difference(allocated, required)
        if expected is None:
            return NUMERIC_RANGE_ISSUE
        expected = max(expected, Decimal(0))
        deviation = _capacity_difference(expected, underprovisioned)
        if deviation is None:
            return NUMERIC_RANGE_ISSUE
        if deviation.copy_abs() > _REPORT_ROUNDING_GBPS:
            return "underprovisioned capacity conflicts with required minus allocated"
        return None

    def select(self, runs: tuple[SavedRun, ...]) -> DemandSelection:
        if not runs:
            return DemandSelection(None, (), message="No simulations loaded. Add a saved run below.")
        included = []
        excluded = []
        for run in runs:
            try:
                included.append((run, self.read(run)))
            except ResultReadError as error:
                excluded.append((run, str(error)))
        if not included:
            return DemandSelection(None, (), tuple(excluded), "No compatible readable demand reports.")
        common = set(included[0][1].periods)
        for _, data in included[1:]:
            common.intersection_update(data.periods)
        if not common:
            return DemandSelection(None, (), tuple(excluded),
                                   "No common positive report period in nodes.csv, links.csv, and "
                                   "demands.csv across compatible visible runs.")
        period = max(common)
        summaries = []
        for run, data in included:
            observations = data.observations.get(period, ())
            try:
                summaries.append(DemandRunSummary(
                    run, observations, data.rejected.get(period, ()),
                    _exact_sum(item.required_gbps for item in observations),
                    _exact_sum(item.satisfied_requested_gbps for item in observations),
                    _exact_sum(item.underprovisioned_gbps for item in observations),
                ))
            except ResultReadError as error:
                excluded.append((run, str(error)))
        message = ("No valid directional demand observations at the common report period."
                   if not any(item.observations for item in summaries) else "")
        return DemandSelection(period, tuple(summaries), tuple(excluded), message)
