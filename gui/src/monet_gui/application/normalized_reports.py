"""Report field mapping and read-only scientific admission."""
from collections import Counter
from contextlib import closing
from copy import deepcopy
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import json
import re
from pathlib import PurePosixPath
from fnmatch import fnmatchcase
from hashlib import sha256
from sys import getsizeof
from types import MappingProxyType
from typing import Mapping

from monet_gui.backend_contract import parse_contract
from monet_gui.application.demand_data import DemandResults, NUMERIC_RANGE_ISSUE
from monet_gui.application.result_reader import (
    CsvReport, InvalidReport, MissingReportColumns, ReportHeaderError, ResultReader, ResultReadError,
    _CSV_COLUMNS,
)


def _convert(field, value):
    if value is None or value in field.get('missing_tokens', []):
        return None
    elif field['type'] == 'string':
        if value == '': raise ValueError('undeclared empty value')
        return value
    elif field['type'] == 'boolean':
        if value not in ('true', 'false'): raise ValueError('expected true/false')
        return value == 'true'
    elif field['type'] == 'integer':
        if re.fullmatch(r'-?[0-9]+', value) is None: raise ValueError('expected integer')
        return int(value)
    else:
        if re.fullmatch(r'[-+]?(?:[0-9]+(?:\.[0-9]*)?(?:[eE][-+]?[0-9]+)?|\.[0-9]+(?:[eE][-+]?[0-9]+)?|(?i:inf(?:inity)?|s?nan))', value) is None: raise ValueError('expected decimal')
        return Decimal(value)  # Retain NaN/Infinity; no scientific exclusion policy here.

@dataclass(frozen=True)
class NormalizedReport:
    profile: str
    fields: tuple
    raw: object
    rows: tuple

    def require(self, expected):
        """Engineering signature: id -> (type, unit), optionally including semantic_version."""
        fields = {f['id']: f for f in self.fields}
        for name, signature in expected.items():
            f = fields.get(name)
            if f is None or f['column'] not in self.raw.columns or (f['type'], f['unit'], f['semantic_version'])[:len(signature)] != signature or len(signature) not in (2,3):
                raise ResultReadError(f'Incompatible semantic field: {name}')
        return self


class NormalizedReports:
    def __init__(self, reader: ResultReader, contract):
        # Revalidate/copy mutable contract dictionaries once; construction does no I/O.
        self.contract = parse_contract(json.dumps(contract.data).encode())
        self.reader = reader
        self._outputs = deepcopy({o['id']: o for o in self.contract.outputs})
        self._cache = {}

    def clear_cache(self):
        self._cache.clear()
        self.reader.clear_cache()

    def read(self, output_id, *, relative_path=None):
        key = (output_id, relative_path)
        if key in self._cache:
            self.reader.check_current()
            return self._cache[key]
        output = self._outputs.get(output_id)
        if output is None or 'mapping' not in output:
            raise ResultReadError(f'No validated mapping for {output_id}')
        mapping = output['mapping']; fields = mapping['fields']
        path = output['path'] if relative_path is None else str(PurePosixPath(relative_path))
        if not fnmatchcase(path, output['path']):
            raise ResultReadError('Report path does not match declared output')
        raw = self.reader._parse_csv(path, fields=fields)
        rows = []
        for line, row in enumerate(raw.rows, 2):
            values = {}
            for field in fields:
                value = row.get(field['column'])
                try:
                    converted = _convert(field, value)
                except (ValueError, InvalidOperation) as error:
                    raise ResultReadError(f'{output_id} line {line}, {field["id"]}: {error}') from error
                values[field['id']] = converted
            rows.append(MappingProxyType(values))
        frozen = tuple(MappingProxyType({**f, 'missing_tokens': tuple(f.get('missing_tokens', []))}) for f in fields)
        result = NormalizedReport(mapping['profile'], frozen, raw, tuple(rows))
        self._cache[key] = result
        return result


def _fields(*identifiers, strings=(), decimals=None, booleans=()):
    return ({name: ('integer', '') for name in ('report_period', *identifiers)}
            | {name: ('string', '') for name in strings}
            | {name: ('decimal', unit) for name, unit in (decimals or {}).items()}
            | {name: ('boolean', '') for name in booleans})


_ENDPOINTS = ('src_id', 'dst_id')
_CAPACITIES = ('required_capacity_gbps', 'allocated_capacity_gbps', 'underprovisioned_capacity_gbps')
_OPTICS = ('gsnr_db', 'gsnr_operational_margin_db')
_SCIENTIFIC_FIELDS = {
    'nodes': _fields('node_id', 'trx_count', 'wss_count', 'mux_demux_count', strings=('operational_state',)),
    'links': _fields('link_id', *_ENDPOINTS, 'num_fibers', 'num_active_fibers', strings=('operational_state',),
                     decimals={'utilization_pct': '%', 'average_utilization_pct': '%'}),
    'fibers': _fields('link_id', *_ENDPOINTS, 'fiber_idx', decimals={'utilization_pct': '%'}),
    'demands': _fields('id', *_ENDPOINTS, decimals=dict.fromkeys(_CAPACITIES, 'Gbps')),
    'lightpaths': _fields('connection_id', *_ENDPOINTS, strings=('lp_type',), booleans=('is_active',),
                          decimals={'route_length_km': 'km', 'bitrate_gbps': 'Gbps', 'bandwidth_ghz': 'GHz',
                                    **dict.fromkeys(_OPTICS, 'dB')}),
}
_RELEASE_FIELDS = {'connections': _fields('connection_id', *_ENDPOINTS),
                   'devices': _fields(), 'p2ps': _fields('id')}

_RELEASE_IMAGE_ID = 'sha256:f5cb51337be68bd80f968947f0613e461a490dca5f166392842cd0317d452b83'
_RELEASE_IMAGE = 'ghcr.io/mirkozeta/monet-rcsa-exercise-tool@' + _RELEASE_IMAGE_ID
# The released topology sources at 87e72750 have these node identities, directed
# link identities/endpoints and baseline fiber counts. Geometry is irrelevant here.
_RELEASE_TOPOLOGIES = {
    'Germany-14nodes': '2433c45b4c1240b3334b3cd31526a832e3d0501c086ed47501a2ba550bdb945f',
    'Spain-21nodes': '7afd8f44e0170ea8082416c84fc5dd7787ff5a9f5cd244079beed54de75f6ef2',
    'USA-14nodes': '7bb2fdffb42c809882ed66d3a9e5442b236668b9217f679800c10ab9e1880cae',
    'Japan-12nodes': 'ed45621d6eb790e5325881ee9fa00f3797deb37a87c1272220d3ff70f1f1230f',
    'UK-21nodes': '6f2153e6ab0d918ae1d602161d8a9f2e280c30f72587dd144ec5a96e97d10197',
    'Europe-20nodes': 'efbc2693f2e072a9bb10a2ef16c7d6b490397ecfd78c921da48eee0b034fdd5c',
}
# Keep only small projected snapshots. Reports beyond the budget are scanned
# without retaining their rows, then parsed if/when an existing provider needs them.
_SNAPSHOT_BYTES = 2 * 1024 * 1024


def _released_scope(metadata, topology):
    arguments = metadata.get('simulator_arguments')
    if not (metadata.get('backend_image') == _RELEASE_IMAGE
            and metadata.get('backend_image_id') == _RELEASE_IMAGE_ID and arguments is not None):
        return False
    if (not isinstance(arguments, list) or len(arguments) != 7
            or any(not isinstance(value, str) or not value.strip() or any(ord(c) < 32 for c in value)
                   for value in arguments)):
        raise ResultReadError('Recorded simulator_arguments: expected seven released CLI positionals.')
    network, routes, k, ordering, bitrate, allocation, _ = arguments
    if (network != topology.identifier or routes not in ('1', '2')
            or re.fullmatch(r'[0-9]{1,10}', k) is None or not 1 <= int(k) <= 2**31 - 1
            or ordering not in ('1', '2', '3', '4') or bitrate not in ('1', '2', '3')
            or allocation not in ('1', '2', '3', '4', '5')):
        raise ResultReadError('Recorded simulator_arguments: CLI values must match the released scenario and topology.')
    recorded = metadata['parameters']
    for name, value in zip(('network', 'route_set', 'k', 'route_ordering', 'bitrate_set',
                            'spectrum_allocation', 'output_folder'), arguments, strict=True):
        if name in recorded and str(recorded[name]) != value:
            raise ResultReadError(f'Recorded simulator_arguments: conflicts with parameters.{name}.')
    try:
        topology_key = (sorted(topology.nodes), sorted(
            (link.id, link.source_id, link.destination_id, sum(link.attributes['fibers'].values()))
            for link in topology.links.values()))
        digest = sha256(json.dumps(topology_key, separators=(',', ':')).encode()).hexdigest()
    except (AttributeError, KeyError, TypeError, ValueError):
        digest = None
    if digest != _RELEASE_TOPOLOGIES.get(network) or digest is None:
        raise ResultReadError(f'Topology {network}: the released directed graph and baseline fibers could not be verified.')
    return True


@dataclass(frozen=True)
class _ScientificReport:
    path: str
    declarations: tuple
    selected: tuple
    profile: str
    legacy_header: tuple | None

    @classmethod
    def from_output(cls, output_id, outputs, required, *, legacy):
        output = outputs.get(output_id)
        mapping = output.get('mapping') if output else None
        if mapping is None and legacy:
            return cls.legacy(output_id + '.csv', output_id, required)
        if mapping is None or output['format'] != 'csv' or any(c in output['path'] for c in '*?['):
            raise ResultReadError(f'{output_id}.csv: a compatible mapped CSV output is required.')
        by_id = {field['id']: field for field in mapping['fields']}
        for key, signature in required.items():
            field = by_id.get(key)
            if field is None or (field['type'], field['unit']) != signature:
                raise ResultReadError(f'{output["path"]}, field {key}: expected type {signature[0]} and unit {signature[1]!r}.')
        return cls(output['path'], _freeze_fields(mapping['fields']),
                   _freeze_fields(by_id[key] for key in required), mapping['profile'], None)

    @classmethod
    def legacy(cls, path, output_id, required):
        fields = ({'id': key, 'column': key, 'type': kind, 'unit': unit,
                   'semantic_version': '', 'missing_tokens': ('', 'N/A') if kind == 'decimal' else ()}
                  for key, (kind, unit) in required.items())
        return cls(path, (), _freeze_fields(fields), 'canonical legacy report',
                   tuple(_CSV_COLUMNS[output_id + '.csv'].split(',')))

    def scan(self, reader, validate, *, budget, keep_raw):
        path = reader._path(self.path)
        size = 0
        captured, raw_rows = [], []
        with closing(reader._csv_records(path, expected=self.legacy_header,
                                         fields=self.declarations or None)) as records:
            columns = next(records)
            try:
                indexes = {field['id']: columns.index(field['column']) for field in self.selected}
            except ValueError as error:
                raise MissingReportColumns(f'{self.path}: missing a mapped scientific column.') from error
            for line, values in enumerate(records, 2):
                row = {}
                try:
                    for field in self.selected:
                        key = field['id']
                        # Backup performance and equipment/route diagnostics do not feed a plot.
                        if row.get('lp_type') == 'backup' and field['type'] == 'decimal':
                            continue
                        row[key] = _convert(field, values[indexes[key]])
                except (ValueError, InvalidOperation) as error:
                    raise _record_error(self.path, row, line, key, str(error)) from error
                validate(row, line)
                if captured is not None:
                    raw = {field['column']: values[indexes[field['id']]] for field in self.selected} if keep_raw else {}
                    size += (getsizeof(row) + sum(getsizeof(value) for value in row.values()) + 64
                             + (getsizeof(raw) + sum(getsizeof(value) for value in raw.values()) + 48 if raw else 0))
                    if budget is not None and size > budget:
                        captured = raw_rows = None
                    else:
                        captured.append(MappingProxyType(row))
                        if keep_raw:
                            raw_rows.append(MappingProxyType(raw))
        if captured is None:
            return None, 0
        return NormalizedReport(self.profile, self.selected, CsvReport(path, columns, tuple(raw_rows)),
                                tuple(captured)), size


def _freeze_fields(fields):
    return tuple(MappingProxyType({**field, 'missing_tokens': tuple(field.get('missing_tokens', ()))})
                 for field in fields)


def _record_error(path, row, line, field, reason):
    period = row.get('report_period')
    identity = ', '.join(f'{key}={row[key]}' for key in
                         ('node_id', 'link_id', 'fiber_idx', 'id', 'connection_id', 'lp_type', *_ENDPOINTS)
                         if key in row)
    location = f'{path}, record {line - 1}'
    if period is not None:
        location += f', period {period}'
    if identity:
        location += f', {identity}'
    return InvalidReport(f'{location}, field {field}: {reason}')


class _ScientificRules:
    def __init__(self, topology, released):
        self.topology = topology
        self.released = released
        self.periods = {}
        self.nodes = set()
        self.links = {}
        self.fiber_counts = Counter()
        self.fibers = set()
        self.connections = {}
        self.connection_directions = {}
        self.demands = {}
        self.demand_directions = {}
        self.pairs = {}
        self.lightpaths = set()
        self.path_directions = {}
        self.p2ps = set()

    def check(self, output, path, row, line):
        def require(condition, field, expected):
            if not condition:
                raise _record_error(path, row, line, field, expected)

        period = row['report_period']
        require(type(period) is int and period >= 0, 'report_period', 'expected a nonnegative integer')
        if self.released:
            allowed = (0, 1) if output == 'devices' else (1,)
            require(period in allowed, 'report_period', f'expected one of {allowed}')
        self.periods.setdefault(output, set()).add(period)

        def identity(field):
            value = row[field]
            require(type(value) is int and value >= 0, field, 'expected a nonnegative integer')
            return value

        def number(field, minimum=None, *, positive=False, optional=False, percentage=False):
            value = row[field]
            if value is None and optional:
                return
            require(isinstance(value, Decimal) and value.is_finite(), field, 'expected a finite number')
            if positive:
                require(value > 0, field, 'expected a positive value')
            elif minimum is not None:
                require(value >= minimum, field, f'expected a value ≥ {minimum}')
            if percentage and self.released:
                require(value <= 100, field, 'expected slot utilization in [0, 100]%')

        def unique(records, key, field):
            require(key not in records, field, f'expected a unique record; duplicate key {key}')

        def stable(records, key, value, field):
            require(records.setdefault(key, value) == value, field, f'expected stable identity for {key}')

        if output == 'nodes':
            node = identity('node_id')
            require(node in self.topology.nodes, 'node_id', 'expected a node in the verified topology')
            unique(self.nodes, (period, node), 'node_id')
            self.nodes.add((period, node))
            for field in ('trx_count', 'wss_count', 'mux_demux_count'):
                identity(field)
        if output in ('nodes', 'links'):
            require(bool((row['operational_state'] or '').strip()), 'operational_state', 'expected an operational state token')
        if output in ('links', 'fibers'):
            link_id = identity('link_id')
            link = self.topology.links.get(link_id)
            pair = tuple(identity(field) for field in _ENDPOINTS)
            require(link is not None and pair == (link.source_id, link.destination_id),
                    'link_id/src_id/dst_id', 'expected the ordered endpoints of this directed topology link')
            number('utilization_pct', 0, percentage=True)
            link_key = period, link_id
            if output == 'links':
                unique(self.links, link_key, 'link_id')
                total = identity('num_fibers')
                active = identity('num_active_fibers')
                require(active <= total, 'num_active_fibers', f'expected at most the reported total ({total})')
                if self.released:
                    require(total > 0, 'num_fibers', 'expected a positive current fiber count on reported links')
                self.links[link_key] = total
                number('average_utilization_pct', 0, percentage=True)
            else:
                index = identity('fiber_idx')
                key = (*link_key, index)
                unique(self.fibers, key, 'fiber_idx')
                self.fibers.add(key)
                if self.released or link_key in self.links:
                    total = self.links.get(link_key, 0)
                    require(index < total, 'fiber_idx', f'expected a same-period link and index in [0, {total})')
                self.fiber_counts[link_key] += 1
        if output in ('demands', 'connections', 'lightpaths'):
            pair = tuple(identity(field) for field in _ENDPOINTS)
            require(pair[0] != pair[1] and all(node in self.topology.nodes for node in pair),
                    'src_id/dst_id', 'expected different known endpoint nodes')
            if output == 'demands':
                demand = identity('id')
                unique(self.demands, (period, demand), 'id')
                unique(self.pairs, (period, *pair), 'src_id/dst_id')
                self.demands[period, demand] = pair
                self.pairs[period, *pair] = demand
                stable(self.demand_directions, demand, pair, 'src_id/dst_id')
                # The ID must also stay stable when the same directional pair reappears.
                stable(self.demand_directions, pair, demand, 'id')
                for field in _CAPACITIES:
                    number(field, 0)
                issue = DemandResults._numeric_issue(row)
                require(issue is None or issue == NUMERIC_RANGE_ISSUE, _CAPACITIES[-1], issue)
            else:
                connection = identity('connection_id')
                key = period, connection
                if output == 'connections':
                    unique(self.connections, key, 'connection_id')
                    self.connections[key] = pair
                    stable(self.connection_directions, connection, pair, 'src_id/dst_id')
                else:
                    kind = row['lp_type']
                    require(kind in ('working', 'backup'), 'lp_type', 'expected working or backup')
                    require(type(row['is_active']) is bool, 'is_active', 'expected a true/false flag')
                    unique(self.lightpaths, (*key, kind), 'lp_type')
                    self.lightpaths.add((*key, kind))
                    stable(self.path_directions, connection, pair, 'src_id/dst_id')
                    if self.released:
                        require(self.connections.get(key) == pair, 'connection_id/src_id/dst_id',
                                'expected a same-period connection with matching endpoints')
                    if kind == 'working':
                        number('bitrate_gbps', 0)
                        number('route_length_km', 0)
                        number('bandwidth_ghz', positive=True)
                        for field in _OPTICS:
                            number(field, optional=not self.released)
        if output == 'p2ps':
            key = period, identity('id')
            unique(self.p2ps, key, 'id')
            self.p2ps.add(key)

    def finish_report(self, output, path):
        if not self.released:
            return

        def missing(field, keys):
            example = sorted(keys)[:4]
            if example:
                raise InvalidReport(f'{path}, period 1, field {field}: '
                                    f'{len(keys)} required record(s) missing, including {example}.')

        if output == 'nodes':
            missing('node_id', {(1, node) for node in self.topology.nodes} - self.nodes)
        if output == 'links':
            missing('link_id', {(1, link) for link in self.topology.links} - self.links.keys())
        if output == 'fibers':
            for key, total in self.links.items():
                if self.fiber_counts[key] != total:
                    raise InvalidReport(f'{path}, period {key[0]}, link_id={key[1]}, field fiber_idx: '
                                        f'expected all {total} indices in [0, {total}); found {self.fiber_counts[key]}.')
        if output == 'demands':
            expected = {(1, source, target) for source in self.topology.nodes
                        for target in self.topology.nodes if source != target}
            missing('src_id/dst_id', expected - self.pairs.keys())

    def check_compatible_periods(self, paths):
        if self.released:
            return
        common = (self.periods.get('nodes', set()) & self.periods.get('links', set())) - {0}
        if not common:
            raise ResultReadError(f'{paths["nodes"]} and {paths["links"]}: no common positive report period.')
        for name in ('fibers', 'demands', 'lightpaths'):
            periods = self.periods.get(name, set())
            if name == 'lightpaths' and not periods:
                continue
            if not common.intersection(periods):
                raise ResultReadError(f'{paths[name]}: no positive report period in common with nodes and links.')


@dataclass(frozen=True)
class ScientificData:
    topology_id: str
    topology: object
    signatures: tuple
    reports: Mapping
    schemas: Mapping

    def check_current(self, run):
        check_report_signatures(run, self.signatures)

    def read(self, reader, output):
        if output in self.reports:
            return self.reports[output]
        report, _ = self.schemas[output].scan(reader, lambda *_: None, budget=None,
                                              keep_raw=output in ('nodes', 'links'))
        self.check_current(reader.saved_run)
        return report


def _report_signatures(reader, paths):
    reader.check_current()
    signatures = []
    for name in paths:
        path = reader._contained_path(name)
        try:
            info = path.stat()
        except (FileNotFoundError, NotADirectoryError):
            signatures.append((name, path, None))
            continue
        except OSError as error:
            raise ResultReadError(f'{name}: report could not be rechecked: {error}') from error
        signatures.append((name, path, info.st_mode, info.st_dev, info.st_ino, info.st_size,
                           info.st_mtime_ns, info.st_ctime_ns))
    return tuple(signatures)


def check_report_signatures(run, signatures):
    if _report_signatures(ResultReader(run), (name for name, *_ in signatures)) != signatures:
        raise ResultReadError('Reports changed after validation. Remove the simulation and re-import it.')


@dataclass(frozen=True)
class ScientificAdmission:
    status: str
    detail: str = ''
    data: ScientificData | None = None
    pending_topology: str | None = None
    invalid_signatures: tuple = ()


def validate_scientific_run(run, contract, resolver, *, interrupted=lambda: False):
    """Check one saved run without mutating readers, Qt models or saved bytes."""
    from monet_gui.application.topology import TopologyError
    from monet_gui.application.topology_resources import TopologyPending

    topology_id = None
    try:
        reader = ResultReader(run)
        # Capture the summary before reading it, even when topology is unavailable.
        signatures = _report_signatures(reader, ('summary.txt',))
        reader.check_summary()
        topology_id = resolver.id_for_run(run)
        topology = resolver.load(topology_id)
        released = _released_scope(run.metadata, topology)
        outputs = {output['id']: output for output in contract.outputs}
        requirements = _RELEASE_FIELDS | _SCIENTIFIC_FIELDS if released else _SCIENTIFIC_FIELDS
        schemas = {name: _ScientificReport.from_output(name, outputs, fields, legacy=not released)
                   for name, fields in requirements.items()}
        paths = {name: schema.path for name, schema in schemas.items()}
        signatures += _report_signatures(reader, paths.values())
        rules = _ScientificRules(topology, released)
        budget = _SNAPSHOT_BYTES
        reports = {}

        for name, schema in schemas.items():
            def check(row, line):
                if interrupted():
                    raise ResultReadError('Scientific validation was interrupted.')
                rules.check(name, schema.path, row, line)

            limits = dict(budget=budget if name in _SCIENTIFIC_FIELDS else 0, keep_raw=name in ('nodes', 'links'))
            try:
                report, size = schema.scan(reader, check, **limits)
            except ReportHeaderError as error:
                if released and isinstance(error, MissingReportColumns):
                    raise InvalidReport(str(error)) from error
                if released or schema.legacy_header is not None:
                    raise
                # The historical fiber and lightpath headers differ in unused
                # diagnostics. Accept only the independently verified exact layout.
                legacy = _ScientificReport.legacy(schema.path, name, requirements[name])
                try:
                    report, size = legacy.scan(reader, check, **limits)
                except ReportHeaderError:
                    raise error from None
                schemas[name] = legacy
            if report is not None and name in _SCIENTIFIC_FIELDS:
                reports[name] = report
                budget -= size
            rules.finish_report(name, schema.path)
        rules.check_compatible_periods(paths)
        data = ScientificData(topology_id, topology, signatures, MappingProxyType(reports),
                              MappingProxyType({name: schemas[name] for name in _SCIENTIFIC_FIELDS}))
        data.check_current(run)
    except TopologyPending as error:
        return ScientificAdmission('Validation Deferred', str(error)[:900], pending_topology=topology_id)
    except InvalidReport as error:
        try:
            check_report_signatures(run, signatures)
        except ResultReadError as changed:
            return ScientificAdmission('Validation Deferred', str(changed)[:900])
        return ScientificAdmission('Invalid Data', str(error)[:900], invalid_signatures=signatures)
    except (ResultReadError, TopologyError, OSError) as error:
        return ScientificAdmission('Validation Deferred', str(error)[:900])
    scope = ('Checked released v0.3.0 scientific rules (recognized image ID, CLI and topology).'
             if released else 'Checked compatible scientific fields and positive report periods. '
                              'Released executable provenance was not established.')
    return ScientificAdmission('Completed', scope, data)
