"""Validated working-lightpath observations shared by scientific plots."""

import re
from dataclasses import dataclass
from decimal import Context, Decimal, DecimalException, localcontext
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from monet_gui.application.network_metrics import decimal_value
from monet_gui.application.network_results import NetworkResults, RunNetworkData
from monet_gui.application.result_reader import ResultReadError
from monet_gui.application.saved_runs import SavedRun


METRIC_FIELDS = {
    "path_length": "route_length_km",
    "gsnr": "gsnr_db",
    "operational_margin": "gsnr_operational_margin_db",
    "spectrum_efficiency": "bitrate_gbps / bandwidth_ghz",
    "bitrate": "bitrate_gbps",
}
_RATIO_CONTEXT = Context(prec=50)
BITRATE_BANDS = (
    ("100–200 Gbps", Decimal(100), Decimal(200)),
    ("200–350 Gbps", Decimal(200), Decimal(350)),
    ("350–500 Gbps", Decimal(350), Decimal(500)),
    ("500–600 Gbps", Decimal(500), Decimal(600)),
)


def bitrate_band(value: Decimal) -> int | None:
    """Classify exact reported Gbps; only the last upper endpoint is closed."""
    for index, (_, lower, upper) in enumerate(BITRATE_BANDS):
        if lower <= value < upper or (index == len(BITRATE_BANDS) - 1 and value == upper):
            return index
    return None


@dataclass(frozen=True)
class BitrateCounts:
    categories: tuple[int, int, int, int]
    out_of_range: int
    invalid: int

    @property
    def total(self) -> int:
        return sum(self.categories)


def _identifier(raw: str, field: str, line: int) -> int:
    if type(raw) is int:
        if raw < 0: raise ResultReadError(f'Invalid {field}: negative identity')
        return raw
    if not isinstance(raw, str) or re.fullmatch(r"[0-9]+", raw) is None:
        raise ResultReadError(f"lightpaths.csv line {line}: invalid {field} {raw!r}.")
    try:
        return int(raw)
    except ValueError as error:
        raise ResultReadError(f"lightpaths.csv line {line}: {field} is too large.") from error


@dataclass(frozen=True)
class LightpathObservation:
    period: int
    connection_id: int
    source_id: int
    destination_id: int
    active: bool
    path_length_km: Decimal | None
    gsnr_db: Decimal | None
    operational_margin_db: Decimal | None
    bitrate_gbps: Decimal | None
    spectrum_efficiency: Decimal | None
    issues: Mapping[str, str]

    def value(self, metric: str) -> Decimal | None:
        return {
            "path_length": self.path_length_km,
            "gsnr": self.gsnr_db,
            "operational_margin": self.operational_margin_db,
            "bitrate": self.bitrate_gbps,
            "spectrum_efficiency": self.spectrum_efficiency,
        }[metric]


@dataclass(frozen=True)
class RunLightpathData:
    periods: frozenset[int]
    observations: Mapping[int, tuple[LightpathObservation, ...]]
    backup_counts: Mapping[int, int]


@dataclass(frozen=True)
class LightpathRunSummary:
    run: SavedRun
    observations: tuple[LightpathObservation, ...]
    backup_count: int

    @property
    def inactive_count(self) -> int:
        return sum(not item.active for item in self.observations)

    def values(self, metric: str) -> tuple[Decimal, ...]:
        if metric not in METRIC_FIELDS:
            raise ValueError(f"Unsupported lightpath metric: {metric}")
        return tuple(value for item in self.observations if (value := item.value(metric)) is not None)

    def issue_counts(self, metric: str) -> Mapping[str, int]:
        if metric not in METRIC_FIELDS:
            raise ValueError(f"Unsupported lightpath metric: {metric}")
        counts: dict[str, int] = {}
        for item in self.observations:
            reason = item.issues.get(metric)
            if reason is not None:
                counts[reason] = counts.get(reason, 0) + 1
        return MappingProxyType(counts)

    @property
    def bitrate_counts(self) -> BitrateCounts:
        counts = [0, 0, 0, 0]
        outside = invalid = 0
        for item in self.observations:
            if item.bitrate_gbps is None:
                invalid += 1
            elif (index := bitrate_band(item.bitrate_gbps)) is None:
                outside += 1
            else:
                counts[index] += 1
        return BitrateCounts(tuple(counts), outside, invalid)


@dataclass(frozen=True)
class LightpathSelection:
    period: int | None
    runs: tuple[LightpathRunSummary, ...]
    excluded: tuple[tuple[SavedRun, str], ...] = ()
    message: str = ""


class LightpathResults:
    """Read each report once; keep working and backup identities separate.

    Every reported working row is in the population, regardless of is_active.
    A missing or invalid metric excludes that observation only from that metric.
    """

    def __init__(self, network_results: NetworkResults):
        self.network_results = network_results
        self._cache: dict[Path, tuple[RunNetworkData, RunLightpathData]] = {}

    def discard_run(self, run: SavedRun):
        self._cache.pop(run.directory, None)

    def read(self, run: SavedRun) -> RunLightpathData:
        network = self.network_results.read(run)
        topology = self.network_results.topology_for(run)
        cached = self._cache.get(run.directory)
        if cached is not None and cached[0] is network:
            return cached[1]
        reader = self.network_results.reader_for(run)
        report = self.network_results.report_for(run, 'lightpaths', {**{k:('integer','') for k in ('report_period','connection_id','src_id','dst_id')}, 'lp_type':('string',''), 'is_active':('boolean',''), **{k:('decimal',u) for k,u in {'route_length_km':'km','gsnr_db':'dB','gsnr_operational_margin_db':'dB','bitrate_gbps':'Gbps','bandwidth_ghz':'GHz'}.items()}})
        rows = report.rows if report is not None else reader.read_csv('lightpaths.csv').rows
        observations: dict[int, list[LightpathObservation]] = {}
        backups: dict[int, int] = {}
        periods: set[int] = set()
        identities: dict[int, tuple[int, int]] = {}
        seen: set[tuple[int, int, str]] = set()
        try:
            for line, row in enumerate(rows, start=2):
                period = _identifier(row["report_period"], "report_period", line)
                connection = _identifier(row["connection_id"], "connection_id", line)
                source = _identifier(row["src_id"], "src_id", line)
                destination = _identifier(row["dst_id"], "dst_id", line)
                if (source not in topology.nodes or
                        destination not in topology.nodes or source == destination):
                    raise ResultReadError(f"lightpaths.csv line {line}: incompatible endpoints "
                                          f"{source}→{destination}.")
                kind = row["lp_type"]
                if kind not in ("working", "backup"):
                    raise ResultReadError(f"lightpaths.csv line {line}: unknown lp_type {kind!r}.")
                if ((report is not None and type(row["is_active"]) is not bool)
                        or (report is None and row["is_active"] not in ("true", "false"))):
                    raise ResultReadError(f"lightpaths.csv line {line}: invalid is_active "
                                          f"{row['is_active']!r}.")
                key = period, connection, kind
                if key in seen:
                    raise ResultReadError(f"lightpaths.csv line {line}: duplicate lightpath {key}.")
                pair = source, destination
                if connection in identities and identities[connection] != pair:
                    raise ResultReadError(f"lightpaths.csv line {line}: connection {connection} "
                                          "changes endpoints.")
                seen.add(key)
                identities[connection] = pair
                periods.add(period)
                if kind == "backup":
                    backups[period] = backups.get(period, 0) + 1
                    continue
                issues: dict[str, str] = {}
                length = decimal_value(row["route_length_km"])
                if length is None or length < 0:
                    issues["path_length"] = "missing, nonfinite, or negative route length"
                    length = None
                gsnr = decimal_value(row["gsnr_db"])
                if gsnr is None:
                    issues["gsnr"] = "missing or nonfinite GSNR (including N/A outside GN mode)"
                margin = decimal_value(row["gsnr_operational_margin_db"])
                if margin is None:
                    issues["operational_margin"] = "missing or nonfinite operational GSNR margin (including N/A outside GN mode)"
                bitrate = decimal_value(row["bitrate_gbps"])
                bandwidth = decimal_value(row["bandwidth_ghz"])
                efficiency = None
                if bitrate is None or bitrate < 0:
                    issues["bitrate"] = "missing, nonfinite, or negative bitrate"
                    issues["spectrum_efficiency"] = "missing, nonfinite, or negative bitrate"
                    bitrate = None
                elif bandwidth is None or bandwidth <= 0:
                    issues["spectrum_efficiency"] = "missing, nonfinite, or nonpositive bandwidth"
                else:
                    try:
                        with localcontext(_RATIO_CONTEXT):
                            efficiency = bitrate / bandwidth
                    except (DecimalException, OverflowError, ValueError):
                        issues["spectrum_efficiency"] = "spectrum efficiency exceeds supported decimal range"
                observations.setdefault(period, []).append(LightpathObservation(
                    period, connection, source, destination, (row["is_active"] if report is not None else row["is_active"] == "true"),
                    length, gsnr, margin, bitrate, efficiency, MappingProxyType(issues)))
        except ResultReadError:
            self.network_results.invalidate_run(run)
            raise
        if not periods and self.network_results.admitted_data is not None and self.network_results.admitted_data(run):
            # A validated header-only report is empty at each usable Network period.
            periods = network.periods
        data = RunLightpathData(
            frozenset(periods & network.periods),
            MappingProxyType({period: tuple(items) for period, items in observations.items()}),
            MappingProxyType(backups))
        self._cache[run.directory] = (network, data)
        return data

    def select(self, runs: tuple[SavedRun, ...]) -> LightpathSelection:
        if not runs:
            return LightpathSelection(None, (), message="No simulations loaded. Add a saved run below.")
        included = []
        excluded = []
        for run in runs:
            try:
                included.append((run, self.read(run)))
            except ResultReadError as error:
                excluded.append((run, str(error)))
        if not included:
            return LightpathSelection(None, (), tuple(excluded),
                                      "No compatible readable lightpath reports.")
        common = set(included[0][1].periods)
        for _, data in included[1:]:
            common.intersection_update(data.periods)
        if not common:
            return LightpathSelection(None, (), tuple(excluded),
                                      "No common positive report period in nodes.csv, links.csv, and "
                                      "lightpaths.csv across compatible visible runs.")
        period = max(common)
        summaries = tuple(LightpathRunSummary(run, data.observations.get(period, ()),
                                               data.backup_counts.get(period, 0))
                          for run, data in included)
        return LightpathSelection(period, summaries, tuple(excluded))
