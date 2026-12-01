"""Validated directional per-fiber utilization observations."""

import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from monet_gui.application.network_metrics import decimal_value
from monet_gui.application.network_results import NetworkResults
from monet_gui.application.result_reader import ResultReadError
from monet_gui.application.saved_runs import SavedRun


def _nonnegative_integer(raw: str, field: str, line: int) -> int:
    if type(raw) is int:
        if raw < 0: raise ResultReadError(f'Invalid {field}: negative identity')
        return raw
    if not isinstance(raw, str) or re.fullmatch(r"[0-9]+", raw) is None:
        raise ResultReadError(f"fibers.csv line {line}: invalid {field} {raw!r}; "
                              "expected a nonnegative integer.")
    try:
        return int(raw)
    except ValueError as error:
        raise ResultReadError(f"fibers.csv line {line}: {field} is too large.") from error


@dataclass(frozen=True)
class FiberObservation:
    period: int
    link_id: int
    fiber_idx: int
    utilization_pct: Decimal | None


@dataclass(frozen=True)
class RunFiberData:
    periods: frozenset[int]
    observations: Mapping[int, tuple[FiberObservation, ...]]


@dataclass(frozen=True)
class FiberRunSummary:
    run: SavedRun
    observations: tuple[FiberObservation, ...]

    @property
    def values(self) -> tuple[Decimal, ...]:
        return tuple(value for item in self.observations
                     if (value := item.utilization_pct) is not None)

    @property
    def missing_count(self) -> int:
        return sum(item.utilization_pct is None for item in self.observations)


@dataclass(frozen=True)
class FiberSelection:
    period: int | None
    runs: tuple[FiberRunSummary, ...]
    excluded: tuple[tuple[SavedRun, str], ...] = ()
    message: str = ""


class FiberResults:
    """One exact report row per (period, directed link, fiber index)."""

    def __init__(self, network_results: NetworkResults):
        self.network_results = network_results
        self._generation = network_results.generation
        self._cache: dict[Path, RunFiberData] = {}

    def read(self, run: SavedRun) -> RunFiberData:
        network = self.network_results.read(run)
        topology = self.network_results.topology_for(run)
        if self._generation != self.network_results.generation:
            self._cache.clear()
            self._generation = self.network_results.generation
        if run.directory in self._cache:
            return self._cache[run.directory]
        reader = self.network_results.reader_for(run)
        normalized = self.network_results.normalized_for(run)
        if normalized is not None:
            report = normalized.read('fibers').require({
                **{k: ('integer', '') for k in ('report_period','link_id','fiber_idx','src_id','dst_id')},
                'utilization_pct': ('decimal', '%')})
            rows = report.rows
        else:
            rows = reader.read_csv("fibers.csv").rows
        observations: dict[int, list[FiberObservation]] = {}
        periods: set[int] = set()
        seen: set[tuple[int, int, int]] = set()
        try:
            for line, row in enumerate(rows, start=2):
                period = _nonnegative_integer(row["report_period"], "report_period", line)
                link_id = _nonnegative_integer(row["link_id"], "link_id", line)
                fiber_idx = _nonnegative_integer(row["fiber_idx"], "fiber_idx", line)
                source = _nonnegative_integer(row["src_id"], "src_id", line)
                destination = _nonnegative_integer(row["dst_id"], "dst_id", line)
                link = topology.links.get(link_id)
                if link is None or (source, destination) != (link.source_id, link.destination_id):
                    raise ResultReadError(f"fibers.csv line {line}: link_id {link_id} endpoints "
                                          f"{source}→{destination} do not match the topology.")
                key = period, link_id, fiber_idx
                if key in seen:
                    raise ResultReadError(f"fibers.csv line {line}: duplicate fiber {key}.")
                seen.add(key)
                periods.add(period)
                observations.setdefault(period, []).append(FiberObservation(
                    period, link_id, fiber_idx, decimal_value(row["utilization_pct"])))
        except ResultReadError:
            self.network_results.invalidate_run(run)
            raise
        data = RunFiberData(
            frozenset(periods & network.periods),
            MappingProxyType({period: tuple(items) for period, items in observations.items()}))
        self._cache[run.directory] = data
        return data

    def select(self, runs: tuple[SavedRun, ...]) -> FiberSelection:
        if not runs:
            return FiberSelection(None, (), message="No simulations loaded. Add a saved run below.")
        included = []
        excluded = []
        for run in runs:
            try:
                included.append((run, self.read(run)))
            except ResultReadError as error:
                excluded.append((run, str(error)))
        if not included:
            return FiberSelection(None, (), tuple(excluded),
                                  "No compatible readable fiber reports.")
        common = set(included[0][1].periods)
        for _, data in included[1:]:
            common.intersection_update(data.periods)
        if not common:
            return FiberSelection(None, (), tuple(excluded),
                                  "No common positive report period in nodes.csv, links.csv, and "
                                  "fibers.csv across compatible visible runs.")
        period = max(common)
        summaries = tuple(FiberRunSummary(run, data.observations.get(period, ()))
                          for run, data in included)
        return FiberSelection(period, summaries, tuple(excluded))
