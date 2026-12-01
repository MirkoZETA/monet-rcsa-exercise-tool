"""Validated immutable presentation only; no Qt, report access or calculations."""
from dataclasses import dataclass, fields
from functools import lru_cache
from types import MappingProxyType
from monet_gui.ui.plot_registry import builtin_plot_specs

BOX_LABELS = ('Box: Q1–Q3', 'Median', 'Whiskers: 1.5×IQR', 'Outliers')


@lru_cache(maxsize=1)
def registered_ids():
    return tuple(s.plot_id for s in builtin_plot_specs(link_box=None, fiber_box=None,
        demand=None, bitrate_groups=None, lightpath=None))


@dataclass(frozen=True)
class PlotPresentation:
    gallery_title: str | None = None
    gallery_description: str | None = None
    figure_title: str | None = None
    x_label: str | None = None
    y_label: str | None = None
    unit: str | None = None
    legend_labels: tuple[str, ...] | MappingProxyType | None = None
    tooltip_text: str = ''
    details_text: str = ''
    show_grid: bool = True
    population_text: str | None = None
    percentage_text: str | None = None
    density_text: str | None = None


def validate_presentation(plot_id, raw):
    if plot_id not in registered_ids():
        raise ValueError(f'Unknown supported plot ID: {plot_id!r}')
    if not isinstance(raw, dict):
        raise ValueError('Plot presentation must be an object.')
    supported = {f.name for f in fields(PlotPresentation)}
    from monet_gui.ui.scientific_explanations import POPULATION_CAPTIONS
    if plot_id not in POPULATION_CAPTIONS:supported.discard('population_text')
    if plot_id != 'demand_difference_percent':supported.discard('percentage_text')
    if plot_id not in ('lightpath_gsnr','lightpath_margin'):supported.discard('density_text')
    if set(raw) - supported:
        raise ValueError(f'Unsupported presentation fields for {plot_id}: {sorted(set(raw)-supported)}')
    for key,value in raw.items():
        if key == 'show_grid':
            if type(value) is not bool:raise ValueError('show_grid must be boolean.')
        elif key == 'legend_labels':
            if plot_id in ('lightpath_gsnr', 'lightpath_margin'):
                keys = {'density', 'median', 'extrema', 'fallback'}
                if plot_id == 'lightpath_margin':keys.add('zero_margin')
                if not isinstance(value,dict) or set(value)-keys:
                    raise ValueError('Violin legend_labels must use supported named entries.')
                labels=value.values()
            else:
                count=2 if plot_id in ('demand_capacity_tbps','demand_capacity_percent') else 4
                if not isinstance(value,list) or len(value)!=count:
                    raise ValueError(f'legend_labels must contain exactly {count} labels.')
                labels=value
            if any(not isinstance(v,str) or not v.strip() or len(v)>500 or '\x00' in v for v in labels):
                raise ValueError('Legend labels must be nonempty text, maximum 500 characters, no NUL.')
        elif not isinstance(value,str) or not value.strip() or len(value)>4000 or '\x00' in value:
            raise ValueError(f'{key} must be nonempty text (maximum 4000 characters, no NUL).')


def resolve_presentation(plot_id, raw=None):
    raw = {} if raw is None else raw
    validate_presentation(plot_id, raw)
    defaults = {}
    if plot_id == 'link_utilization_box':
        defaults = dict(figure_title='Directional link utilization distribution', x_label='Simulation',
                        y_label=f"Link utilization ({raw.get('unit','%')})", unit='%',legend_labels=BOX_LABELS)
    elif plot_id == 'lightpath_bitrate_groups':
        # Interval definitions/populations stay in the scientific implementation.
        from monet_gui.ui.scientific_explanations import BITRATE_INTERVAL_LABELS
        defaults = dict(figure_title='Provisioned Working Lightpaths by Bitrate',x_label='Simulation',
                        y_label='Number of provisioned working lightpaths',unit='Gbps',legend_labels=tuple(label.replace('Gbps', raw.get('unit','Gbps')) for label in BITRATE_INTERVAL_LABELS))
    else:
        from monet_gui.ui.scientific_rendering import PLOT_DEFINITIONS
        spec=next(s for s in builtin_plot_specs(link_box=None,fiber_box=None,demand=None,
                                              bitrate_groups=None,lightpath=None) if s.plot_id==plot_id)
        unit=raw.get('unit',spec.units)
        if plot_id == 'fiber_utilization_box':
            title='Fiber Utilization Distribution';ylabel=f'Fiber utilization ({unit})'
        elif plot_id.startswith('demand_capacity'):
            title='Satisfied vs underprovisioned requested capacity'
            ylabel=(f'Directional-demand capacity ({unit})' if plot_id.endswith('tbps') else
                    f'Share of requested directional-demand capacity ({unit})')
        elif plot_id.startswith('demand_difference'):
            title='Allocated − required per directional demand';ylabel=f'Allocated − required ({unit})'
        else:
            title,ylabel,_,_=PLOT_DEFINITIONS[plot_id]
            ylabel=ylabel.replace(f'({spec.units})',f'({unit})')
        labels=BOX_LABELS
        if plot_id.startswith('demand_capacity'):labels=('Satisfied requested','Underprovisioned')
        elif plot_id in ('lightpath_gsnr','lightpath_margin'):
            labels=dict(density='Relative density',median='Median',extrema='Observed min–max',fallback='Median fallback')
            if plot_id=='lightpath_margin':labels['zero_margin']='Zero reported margin'
        defaults=dict(figure_title=title,x_label='Simulation',y_label=ylabel,unit=unit,legend_labels=labels)
    from monet_gui.ui.scientific_explanations import POPULATION_CAPTIONS, PERCENT_DIFFERENCE_CAPTION, DENSITY_NOTE
    if plot_id in POPULATION_CAPTIONS:defaults['population_text']=POPULATION_CAPTIONS[plot_id]
    if plot_id=='demand_difference_percent':defaults['percentage_text']=PERCENT_DIFFERENCE_CAPTION
    if plot_id in ('lightpath_gsnr','lightpath_margin'):defaults['density_text']=DENSITY_NOTE
    values = {**defaults, **raw}
    if isinstance(defaults.get('legend_labels'),dict):
        values['legend_labels']=MappingProxyType({**defaults['legend_labels'],**raw.get('legend_labels',{})})
    elif 'legend_labels' in values:values['legend_labels']=tuple(values['legend_labels'])
    return PlotPresentation(**values)


def presentations_from_contract(contract):
    definitions = {p['id']:p.get('presentation',{}) for p in contract.plots}
    return MappingProxyType({key:resolve_presentation(key,definitions.get(key)) for key in registered_ids()})
