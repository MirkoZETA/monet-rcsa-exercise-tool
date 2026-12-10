"""Small, read-only extraction of verified node/link reports for the Inspector."""

import re
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from monet_gui.application.result_reader import ResultReader, ResultReadError
from monet_gui.application.saved_runs import SavedRun
from monet_gui.application.topology import Topology, TopologyError
from monet_gui.application.topology_resources import TopologyPending


NODE_METRICS = ("trx_count", "wss_count", "mux_demux_count", "operational_state")
LINK_METRICS = ("utilization_pct", "average_utilization_pct", "num_active_fibers", "operational_state")


@dataclass(frozen=True)
class RunNetworkData:
    nodes: Mapping[tuple[int, int], Mapping[str, object]]
    links: Mapping[tuple[int, int], Mapping[str, object]]
    periods: frozenset[int]
    source_rows: Mapping = field(default_factory=dict)
    source_columns: Mapping = field(default_factory=dict)

    def raw_cell(self, output, period, identifier, semantic):
        raw = self.source_rows.get((output, period, identifier))
        if raw is not None:
            return raw.get(self.source_columns[output][semantic])
        rows = self.nodes if output == 'nodes' else self.links
        return rows[(period, identifier)][semantic]


@dataclass(frozen=True)
class NetworkMetricData:
    runs: tuple[tuple[SavedRun, RunNetworkData], ...]
    period: int | None
    excluded: tuple[tuple[SavedRun, str], ...]
    message: str = ""


def _integer(value, field):
    if type(value) is int:
        if value < 0: raise ResultReadError(f'Invalid {field}: negative identity')
        return value
    if not isinstance(value,str) or re.fullmatch(r"[0-9]+", value) is None:
        raise ResultReadError(f"Invalid {field}: {value!r}; expected a nonnegative integer.")
    try:
        return int(value)
    except ValueError as error:
        raise ResultReadError(f"Invalid {field}: integer is too large.") from error


class NetworkResults:
    """Retain one ResultReader and indexed result for each imported run snapshot.

    Compatibility requires an explicit recorded backend network token plus valid
    report identities. Missing rows are allowed; unknown IDs, conflicting link
    endpoints and duplicate period/ID records are not interpreted as metrics.
    """

    def __init__(self, topology: Topology, contract=None, *, topology_resolver=None):
        self.topology = topology
        self.topology_resolver = topology_resolver
        self.per_run_topology = False  # Gallery opts in; Network modes retain explicit binding.
        self.prepare_topology = None  # Optional GUI boundary; no Docker work here.
        self.admitted_data = None
        self._validated_topologies = {}
        self.contract = contract
        self.generation = 0
        self._readers: dict[Path, ResultReader] = {}
        self._data: dict[Path, RunNetworkData] = {}
        self._normalized = {}

    def bind_topology(self, topology):
        """Invalidate graph-validated indexes, retaining raw/normalized reports."""
        if topology is self.topology:
            return False
        self.topology = topology
        self._data.clear()
        self._validated_topologies.clear()
        self.generation += 1
        return True

    def reader_for(self, run):
        directory = run.directory
        admission = self.admitted_data(run) if self.admitted_data is not None else None
        reader = self._readers.get(directory)
        if reader is None or reader.saved_run is not run:
            reader = ResultReader(run)
            reader.check_current()
            self._data.pop(directory, None)
            self._validated_topologies.pop(directory, None)
            self._normalized.pop(directory, None)
            if (admission is None and self.contract is not None
                    and self.contract.data['result_profile'] == 'monet-reports/0.3.0'):
                from monet_gui.application.normalized_reports import NormalizedReports
                self._normalized[directory] = NormalizedReports(reader, self.contract)
            self._readers[directory] = reader
        else:
            reader.check_current()
        return reader

    def normalized_for(self, run):
        self.reader_for(run)
        return self._normalized.get(run.directory)

    def report_for(self, run, output, requirements):
        admission = self.admitted_data(run) if self.admitted_data is not None else None
        if admission is not None:
            return admission.read(self.reader_for(run), output).require(requirements)
        facade = self.normalized_for(run)
        if facade is None:
            return None  # Without a contract, callers read the raw report.
        return facade.read(output).require(requirements)

    def clear_cache(self):
        self.generation += 1
        self._data.clear()
        self._validated_topologies.clear()
        for facade in self._normalized.values():
            facade.clear_cache()
        for reader in self._readers.values():
            reader.clear_cache()

    def invalidate_run(self, run):
        """A bad Gallery record must not evict other runs' valid report caches."""
        if not self.per_run_topology:
            self.clear_cache()
            return
        self._data.pop(run.directory, None)
        self._validated_topologies.pop(run.directory, None)
        if run.directory in self._normalized:
            self._normalized[run.directory].clear_cache()
        if run.directory in self._readers:
            self._readers[run.directory].clear_cache()

    def topology_for(self, run):
        """Gallery validates each run independently; Network modes stay bound."""
        if self.per_run_topology:
            admission = self.admitted_data(run) if self.admitted_data is not None else None
            if admission is not None:
                return admission.topology
            try:
                return self.topology_resolver.load_for_run(run)
            except TopologyPending as error:
                if self.prepare_topology is not None:
                    identifier = self.topology_resolver.id_for_run(run)
                    raise ResultReadError(self.prepare_topology(identifier)) from error
                raise ResultReadError(str(error)) from error
            except TopologyError as error:
                raise ResultReadError(str(error)) from error
        if self.topology is None:
            raise ResultReadError("Topology resource is loading or unavailable.")
        return self.topology

    def discard_run(self, run):
        for cache in (self._readers, self._normalized, self._data, self._validated_topologies):
            cache.pop(run.directory, None)

    def read(self, run: SavedRun) -> RunNetworkData:
        if self.admitted_data is not None:
            self.admitted_data(run, fresh=True)
        topology = self.topology_for(run)
        if run.status != "completed":
            raise ResultReadError("Simulation is not successfully completed.")
        if self.topology_resolver is not None:
            try:
                entry = self.topology_resolver.definition(self.topology_resolver.id_for_run(run))
                network = entry.token
            except TopologyError as error:
                raise ResultReadError(str(error)) from error
        else:
            parameters = run.metadata.get("parameters")
            network = parameters.get("network") if isinstance(parameters, dict) else None
            if not isinstance(network, str) or not network:
                raise ResultReadError("Cannot verify topology: recorded parameters.network is missing.")
        if network != topology.identifier:
            raise ResultReadError(f"Incompatible topology: recorded network {network!r}; "
                                  f"the map represents {topology.identifier!r}.")
        reader = self.reader_for(run)
        if (run.directory in self._data
                and self._validated_topologies.get(run.directory) is topology):
            return self._data[run.directory]
        if run.directory in self._data:
            self.generation += 1  # A changed graph must also invalidate dependent domain indexes.
        indexed = []
        source_rows, source_columns = {}, {}
        for output, id_field in (("nodes", "node_id"), ("links", "link_id")):
            filename = output + ".csv"
            records = {}
            requirements = {k: ('integer','') for k in
                (('report_period','node_id','trx_count','wss_count','mux_demux_count') if output=='nodes'
                 else ('report_period','link_id','src_id','dst_id','num_active_fibers'))}
            requirements['operational_state'] = ('string','')
            if output=='links':
                requirements.update({k:('decimal','%') for k in ('utilization_pct','average_utilization_pct')})
            report = self.report_for(run, output, requirements)
            rows = report.rows if report is not None else reader.read_csv(filename).rows
            if report is not None:
                source_columns[output] = MappingProxyType({f['id']:f['column'] for f in report.fields})
            for position, row in enumerate(rows):
                period = _integer(row["report_period"], f"{filename} report_period")
                identifier = _integer(row[id_field], f"{filename} {id_field}")
                if id_field == "node_id":
                    if identifier not in topology.nodes:
                        raise ResultReadError(f"Incompatible report: unknown node_id {identifier}.")
                else:
                    link = topology.links.get(identifier)
                    endpoints = (_integer(row["src_id"], "src_id"), _integer(row["dst_id"], "dst_id"))
                    if link is None or endpoints != (link.source_id, link.destination_id):
                        raise ResultReadError(f"Incompatible report: link_id {identifier} endpoints "
                                              f"{endpoints} do not match the topology.")
                key = period, identifier
                if key in records:
                    raise ResultReadError(f"Ambiguous {filename}: duplicate period/ID {key}.")
                records[key] = row
                if report is not None:
                    source_rows[(output,*key)] = report.raw.rows[position]
            indexed.append(records)
        nodes, links = indexed
        periods = frozenset(period for period, _ in nodes if period > 0) & frozenset(
            period for period, _ in links if period > 0)
        data = RunNetworkData(MappingProxyType(nodes), MappingProxyType(links), periods, MappingProxyType(source_rows), MappingProxyType(source_columns))
        self._data[run.directory] = data
        self._validated_topologies[run.directory] = topology
        return data

    def select(self, runs: tuple[SavedRun, ...], *, compare=False) -> NetworkMetricData:
        if compare and (len(runs) != 2 or len({run.directory for run in runs}) != 2):
            return NetworkMetricData((), None, (), "Compare requires two distinct runs.")
        if compare and self.topology_resolver is not None:
            try:
                if len({self.topology_resolver.id_for_run(run) for run in runs}) != 1:
                    return NetworkMetricData((), None, (), "Compare requires the same stable topology ID.")
            except TopologyError as error:
                return NetworkMetricData((), None, (), str(error))
        included, excluded = [], []
        for run in runs:
            try:
                included.append((run, self.read(run)))
            except ResultReadError as error:
                excluded.append((run, str(error)))
        if compare and len(included) != 2:
            return NetworkMetricData((), None, tuple(excluded),
                                     "Compare requires two compatible runs with readable reports.")
        if not included:
            return NetworkMetricData((), None, tuple(excluded), "No compatible readable runs.")
        common = set(included[0][1].periods)
        for _, data in included[1:]:
            common.intersection_update(data.periods)
        if not common:
            return NetworkMetricData(tuple(included), None, tuple(excluded),
                                     "No common positive report period in nodes.csv and links.csv "
                                     "across the selected compatible runs.")
        return NetworkMetricData(tuple(included), max(common), tuple(excluded))
