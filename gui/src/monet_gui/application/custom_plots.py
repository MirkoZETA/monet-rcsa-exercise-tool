"""Versioned custom CSV plot definitions and user settings."""

from dataclasses import asdict, dataclass, fields
import json
import re
from uuid import uuid4

from monet_gui.application.result_reader import csv_relative_path
from monet_gui.plot_presentation_config import PlotAppearance


CUSTOM_CATEGORY = 'Custom Plots'
CHARTS = {'scatter': 'Scatter', 'line': 'Line', 'bar': 'Bar',
          'histogram': 'Histogram', 'box': 'Box Plot'}
AGGREGATIONS = {'none': 'None', 'count': 'Count', 'mean': 'Mean', 'sum': 'Sum'}
ORDERS = {'original': 'Original row order', 'ascending': 'Ascending X', 'descending': 'Descending X'}
PERIODS = {'all': 'All', 'latest': 'Latest per run', 'specific': 'Specific period'}
SCALES = {'linear': 'Linear', 'log': 'Logarithmic'}
XY_CHARTS = ('scatter', 'line', 'bar')
SETTINGS_GROUP = 'custom_plots/definitions'
_ID = re.compile(r'custom_[0-9a-f]{32}')


@dataclass(frozen=True)
class PlotDefinition:
    plot_id: str
    name: str
    title: str
    chart: str
    report: str
    x: str | None
    y: str | None
    x_label: str = ''
    y_label: str = ''
    aggregation: str = 'none'
    order: str = 'original'
    bins: int | None = None
    period_mode: str = 'all'
    period: int | None = None
    x_scale: str = 'linear'
    y_scale: str = 'linear'
    appearance: PlotAppearance = PlotAppearance()
    legacy_raw: str | None = None

    @property
    def uses_x(self):
        return self.chart != 'box'

    @property
    def uses_y(self):
        return self.chart != 'histogram' and self.aggregation != 'count'

    @property
    def numeric_x(self):
        return self.uses_x and self.chart != 'bar'


def new_plot_id():
    return f'custom_{uuid4().hex}'


def _text(value, label, *, limit=100, required=False):
    if (not isinstance(value, str) or len(value) > limit or
            (required and not value.strip()) or (value and not value.isprintable())):
        raise ValueError(f'{label} must be printable text of at most {limit} characters.')


def _choice(value, choices, label):
    if not isinstance(value, str) or value not in choices:
        raise ValueError(f'Unsupported {label}.')


def validate_definition(definition):
    if definition.legacy_raw is not None:
        raise ValueError('Review the report, columns, and options in Edit to use this earlier definition.')
    csv_relative_path(definition.report)
    _text(definition.report, 'Report path', limit=4096, required=True)
    for column, used in ((definition.x, definition.uses_x), (definition.y, definition.uses_y)):
        if used:
            # Headers are stored verbatim, including leading/trailing whitespace.
            if not isinstance(column, str) or not column or len(column) > 4096 or '\0' in column:
                raise ValueError('Choose an exact header for each required field.')
        elif column is not None:
            raise ValueError('This chart has an unused column selection.')
    _choice(definition.aggregation, AGGREGATIONS, 'aggregation')
    _choice(definition.order, ORDERS, 'ordering')
    _choice(definition.period_mode, PERIODS, 'period selection')
    _choice(definition.x_scale, SCALES, 'X scale')
    _choice(definition.y_scale, SCALES, 'Y scale')
    if definition.chart not in XY_CHARTS and (definition.aggregation != 'none' or definition.order != 'original'):
        raise ValueError('This chart uses individual observations.')
    if (definition.chart == 'histogram') != (definition.bins is not None):
        raise ValueError('Bins apply to histograms.')
    if definition.bins is not None and (type(definition.bins) is not int or not 2 <= definition.bins <= 100):
        raise ValueError('Choose 2 to 100 histogram bins.')
    if (definition.period_mode == 'specific') != (definition.period is not None):
        raise ValueError('Choose a specific report period.')
    if definition.period is not None and type(definition.period) is not int:
        raise ValueError('Report period must be an integer.')
    if not definition.numeric_x and definition.x_scale != 'linear':
        raise ValueError('Log scale requires a numeric axis.')


def definition_json(definition):
    if definition.legacy_raw is not None:
        old = json.loads(definition.legacy_raw)
        appearance = asdict(definition.appearance)
        if old.get('appearance') == appearance:
            return definition.legacy_raw
        old['appearance'] = appearance
        return json.dumps(old, ensure_ascii=False)
    data = asdict(definition)
    del data['legacy_raw']
    return json.dumps({'version': 2, **data}, ensure_ascii=False)


def _object_pairs(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('Duplicate definition property.')
    return result


def _common(data):
    appearance = PlotAppearance(**data['appearance'])
    if (type(appearance.use_simulation_colors) is not bool or type(appearance.show_legend) is not bool
            or (appearance.show_grid is not None and type(appearance.show_grid) is not bool)
            or not isinstance(appearance.common_color, str)
            or not re.fullmatch(r'#[0-9a-fA-F]{6}', appearance.common_color)):
        raise ValueError('Invalid appearance.')
    if not isinstance(data['plot_id'], str) or not _ID.fullmatch(data['plot_id']):
        raise ValueError('Invalid custom plot ID.')
    _text(data['name'], 'Name', required=True, limit=80)
    for key in ('title', 'x_label', 'y_label'):
        _text(data[key], key)
    _choice(data['chart'], CHARTS, 'chart type')
    return appearance


def parse_definition(raw):
    if not isinstance(raw, str) or len(raw) > 65536:
        raise ValueError('Invalid plot definition size.')
    data = json.loads(raw, object_pairs_hook=_object_pairs)
    if not isinstance(data, dict) or type(data.get('version')) is not int:
        raise ValueError('Invalid plot definition version.')
    try:
        version = data.pop('version')
        if version not in (1, 2):
            raise ValueError('Unsupported plot definition version.')
        data['appearance'] = _common(data)
        if version == 1:
            # Keep the original payload until the owner of the definition elects
            # to use literal CSV columns and the new population semantics.
            common = {key: data[key] for key in ('plot_id', 'name', 'title', 'chart', 'x_label', 'y_label', 'appearance')}
            bins = data.get('bins')
            aggregation = data.get('aggregation')
            inventory = data.get('inventory') is True
            return PlotDefinition(
                **common, report='', x=None, y=None, legacy_raw=raw,
                bins=bins if type(bins) is int and 2 <= bins <= 100 else None,
                aggregation=aggregation if isinstance(aggregation, str) and aggregation in AGGREGATIONS else 'none',
                order='ascending' if data['chart'] in ('line', 'bar') else 'original',
                period_mode='specific' if inventory else 'all', period=0 if inventory else None,
            )
        if set(data) != {field.name for field in fields(PlotDefinition)} - {'legacy_raw'}:
            raise ValueError('Invalid plot definition properties.')
        definition = PlotDefinition(**data)
        validate_definition(definition)
        return definition
    except (TypeError, KeyError) as error:
        raise ValueError('Invalid plot definition structure.') from error


def repair_suggestions(definition, contract):
    """Offer explicit editing hints without activating the old definition."""
    raw = json.loads(definition.legacy_raw)
    output = next((item for item in contract.outputs if item['id'] == raw.get('output_id')), {})
    declared = {field['id']: field for field in output.get('mapping', {}).get('fields', ())}
    old_bindings = raw.get('bindings')
    bindings = {item['field_id']: item for item in old_bindings
                if isinstance(item, dict) and isinstance(item.get('field_id'), str)
                } if isinstance(old_bindings, list) else {}

    def hint(axis):
        key = raw.get(axis)
        if not isinstance(key, str):
            return None
        current, previous = declared.get(key, {}), bindings.get(key, {})
        if all(current.get(k) == previous.get(k) for k in ('unit', 'semantic_version')) and (
                current.get('type') == previous.get('kind')):
            return current.get('column')
        return None

    path = output.get('path', '')
    try:
        csv_relative_path(path)
    except ValueError:
        path = ''
    return path, hint('x'), hint('y')


class CustomPlotStore:
    """One validated JSON definition per stable ID in application QSettings."""

    def __init__(self, settings):
        self.settings = settings
        self.definitions = {}
        self.skipped = 0
        # Read flat children only. Arbitrary settings subgroups cannot become definitions.
        fallbacks = settings.fallbacksEnabled()
        settings.setFallbacksEnabled(False)
        settings.beginGroup(SETTINGS_GROUP)
        try:
            for key in settings.childKeys():
                try:
                    definition = parse_definition(settings.value(key))
                    if definition.plot_id != key:
                        raise ValueError('Settings key and plot ID differ.')
                except (ValueError, RecursionError):
                    self.skipped += 1
                else:
                    self.definitions[key] = definition
        finally:
            settings.endGroup()
            settings.setFallbacksEnabled(fallbacks)

    def save(self, definition):
        raw = definition_json(definition)
        parse_definition(raw)
        self._write(definition.plot_id, raw)
        self.definitions[definition.plot_id] = definition

    def delete(self, plot_id):
        self._write(plot_id, None)
        del self.definitions[plot_id]

    def _write(self, plot_id, raw):
        key = f'{SETTINGS_GROUP}/{plot_id}'
        settings = self.settings
        fallbacks = settings.fallbacksEnabled()
        settings.setFallbacksEnabled(False)
        try:
            previous = settings.value(key)
            if raw is None:
                settings.remove(key)
            else:
                settings.setValue(key, raw)
            settings.sync()
            if settings.status() != settings.Status.NoError:
                if previous is None:
                    settings.remove(key)
                else:
                    settings.setValue(key, previous)
                raise ValueError('Could not write custom plots to application settings.')
        finally:
            settings.setFallbacksEnabled(fallbacks)
