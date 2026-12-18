"""Explore arbitrary contained report CSVs and prepare immutable chart populations."""

from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from itertools import islice
from math import fsum, isfinite
import re
from typing import NamedTuple

import numpy as np

from monet_gui.application.custom_plots import validate_definition
from monet_gui.application.normalized_reports import report_signatures
from monet_gui.application.result_reader import ResultReader, ResultReadError
from monet_gui.application.saved_runs import SavedRun


def discover_reports(runs):
    """Report choices are the union across the currently eligible source runs."""
    sources = defaultdict(list)
    for run in runs:
        try:
            for path in ResultReader(run).csv_paths():
                sources[path].append(run)
        except (OSError, ResultReadError):
            # A stale run contributes no paths. The opened plot reports the error.
            continue
    return dict(sorted(sources.items(), key=lambda item: (item[0].casefold(), item[0])))


def preview_report(run, relative, limit=8):
    reader = ResultReader(run)
    before = report_signatures(reader, (relative,))
    with closing(reader.exploration_records(relative)) as records:
        columns = next(records)
        rows = tuple(map(tuple, islice(records, limit)))
    if report_signatures(reader, (relative,)) != before:
        raise ResultReadError('The source changed while reading the preview.')
    return columns, rows


class Observation(NamedTuple):
    x: float | str | None
    y: float | None


@dataclass(frozen=True)
class Series:
    run: SavedRun
    observations: tuple[Observation, ...]
    n: int
    rows: int
    missing: int
    invalid: int
    log_rows: int
    other_periods: int
    invalid_periods: int
    period: int | None


@dataclass(frozen=True)
class Selection:
    series: tuple[Series, ...] = ()
    excluded: tuple = ()
    edges: tuple = ()
    message: str = ''


@dataclass(frozen=True)
class _Projection:
    run: SavedRun
    identity: tuple
    series: Series | None = None
    error: str = ''


_NUMBER = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?')
_INTEGER = re.compile(r'[+-]?[0-9]+')


def _numeric(cell):
    if not _NUMBER.fullmatch(cell.strip()):
        raise ValueError('Expected a finite decimal value.')
    number = Decimal(cell.strip())
    floating = float(number)
    if not isfinite(floating) or (number and not 1e-100 <= abs(floating) <= 1e100):
        raise ValueError('Numeric value is outside the supported plotting range.')
    return number


def _period(cell):
    try:
        return int(cell.strip()) if _INTEGER.fullmatch(cell.strip()) else None
    except ValueError:
        return None


def _sort_key(value):
    if isinstance(value, Decimal):
        return (0, value)
    try:
        return (0, _numeric(value))
    except (ValueError, InvalidOperation):
        return (1, value)


def period_label(definition, series):
    if definition.period_mode == 'all':
        return 'All records'
    return f'Period {series.period}'


class CustomPlotData:
    """Panel-local prepared data, reusable while every attempted source is current."""

    def __init__(self):
        self._projections = {}
        self._key = None

    @staticmethod
    def _identity(run, relative):
        try:
            reader = ResultReader(run)
            signatures = report_signatures(reader, (relative,))
            reader.exploration_csv_path(relative)
            return signatures, ''
        except (OSError, ResultReadError) as error:
            return (), str(error)

    def sources_current(self):
        return all(item.identity == self._identity(item.run, self._key[0])
                   for item in self._projections.values())

    def select(self, definition, active_runs):
        try:
            validate_definition(definition)
        except ValueError as error:
            self._projections.clear()
            return Selection(message=f'Custom plot needs editing. {error}')
        key = (definition.report, definition.chart, definition.x, definition.y, definition.aggregation,
               definition.order, definition.period_mode, definition.period, definition.x_scale, definition.y_scale)
        if key != self._key:
            self._projections.clear()
            self._key = key
        requested = tuple(run for run in active_runs.runs if active_runs.appearance(run).visible)
        visible = {id(run) for run in active_runs.visible_runs}
        excluded, series, projections = [], [], {}
        for run in requested:
            state = active_runs.admission(run)
            if id(run) not in visible or state is None or state.data is None:
                excluded.append((run, state.detail if state and state.detail else 'Scientific validation is required.'))
                continue
            identity = self._identity(run, definition.report)
            item = self._projections.get(run.directory)
            if item is None or item.run is not run or item.identity != identity:
                item = self._project(run, identity, definition)
            projections[run.directory] = item
            if item.error:
                excluded.append((run, item.error))
            else:
                series.append(item.series)
        self._projections = projections
        if series:
            edges = _histogram_edges(series, definition) if definition.chart == 'histogram' else ()
            return Selection(tuple(series), tuple(excluded), edges)
        if requested:
            message = 'No eligible simulation has plottable rows for this CSV and configuration.'
        elif active_runs.runs:
            message = 'Show a validated simulation in Active Simulations to see this plot.'
        else:
            message = 'No simulations loaded. Add a saved run in Active Simulations.'
        return Selection(excluded=tuple(excluded), message=message)

    def _project(self, run, identity, definition):
        _, error = identity
        if error:
            return _Projection(run, identity, error=error)
        try:
            series = _read_population(run, definition)
            if self._identity(run, definition.report) != identity:
                raise ResultReadError('The report changed while being read.')
            if not series.n:
                raise ResultReadError(f'No plottable rows. {row_summary(series)}')
            return _Projection(run, identity, series=series)
        except (OSError, ResultReadError) as error:
            return _Projection(run, identity, error=str(error))


def _read_population(run, definition):
    # For Latest, replace the previous period's candidate population whenever a
    # higher period is seen. This works even when the file is in arbitrary order.
    expected_period = definition.period
    mode = definition.period_mode
    population = []
    missing = invalid = other = invalid_periods = kept = 0
    with closing(ResultReader(run).exploration_records(definition.report)) as records:
        header = next(records)
        required = tuple(key for key in (definition.x, definition.y,
                         'report_period' if mode != 'all' else None) if key is not None)
        absent = dict.fromkeys(key for key in required if key not in header)
        if absent:
            raise ResultReadError(f'Missing CSV columns: {", ".join(repr(key) for key in absent)}.')
        xi = header.index(definition.x) if definition.uses_x else None
        yi = header.index(definition.y) if definition.uses_y else None
        pi = header.index('report_period') if mode != 'all' else None
        for row in records:
            if pi is not None:
                period = _period(row[pi])
                if period is None:
                    invalid_periods += 1
                    continue
                if mode == 'latest' and (expected_period is None or period > expected_period):
                    expected_period = period
                    other += kept
                    kept = missing = invalid = 0
                    population.clear()
                if period != expected_period:
                    other += 1
                    continue
            kept += 1
            x, y = row[xi] if xi is not None else None, row[yi] if yi is not None else None
            if (x is not None and not x.strip()) or (y is not None and not y.strip()):
                missing += 1
                continue
            try:
                population.append((_numeric(x) if definition.numeric_x else x,
                                   float(_numeric(y)) if y is not None else None))
            except (ValueError, InvalidOperation, OverflowError):
                invalid += 1

    aggregation = definition.aggregation
    if aggregation != 'none':
        groups = defaultdict(list)
        for x, y in population:
            groups[x].append(y)
        items = [(x, len(values) if aggregation == 'count' else
                  fsum(values) / len(values) if aggregation == 'mean' else fsum(values), len(values))
                 for x, values in groups.items()]
    else:
        items = [(x, y, 1) for x, y in population]
    if definition.order != 'original':
        items.sort(key=lambda item: _sort_key(item[0]), reverse=definition.order == 'descending')

    observations = []
    log_rows = 0
    for x, y, count in items:
        if ((definition.x_scale == 'log' and x <= 0) or
                (definition.y_scale == 'log' and y is not None and y <= 0)):
            log_rows += count
        else:
            observations.append(Observation(float(x) if definition.numeric_x else x, y))
    return Series(run, tuple(observations), len(population) - log_rows, kept, missing, invalid, log_rows,
                  other, invalid_periods, expected_period)


def row_summary(series):
    return (f'{series.rows} selected rows, {series.missing} blank, {series.invalid} invalid numeric, '
            f'{series.log_rows} excluded by log scale, {series.other_periods} outside the selected period, '
            f'{series.invalid_periods} invalid periods.')


def _histogram_edges(series, definition):
    lower = min(min(row.x for row in item.observations) for item in series)
    upper = max(max(row.x for row in item.observations) for item in series)
    bins = definition.bins
    spacing = float(np.spacing(max(abs(lower), abs(upper)))) * bins
    if definition.x_scale == 'log':
        if upper <= lower * (1 + 1e-10):
            lower, upper = lower / 1.1, upper * 1.1
        edges = np.geomspace(lower, upper, bins + 1)
        edges[0], edges[-1] = lower, upper
    else:
        if lower == upper or upper - lower < 2 * spacing:
            pad = max(.5, spacing) if lower == upper else spacing
            lower, upper = lower - pad, upper + pad
        edges = np.linspace(lower, upper, bins + 1)
    return tuple(edges)
