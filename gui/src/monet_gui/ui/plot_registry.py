"""Plot discovery metadata and factories, independent of the gallery layout."""

from __future__ import annotations
from typing import TYPE_CHECKING
from collections.abc import Callable, Iterable
from dataclasses import dataclass

if TYPE_CHECKING:
    from PyQt6.QtWidgets import QWidget


PLOT_CATEGORIES = ("Utilization", "Demand & Capacity", "Lightpaths & Optical Performance")


@dataclass(frozen=True)
class PlotSpec:
    plot_id: str
    category: str
    title: str
    tab_title: str
    description: str
    plot_type: str
    units: str | None
    create: Callable[[], QWidget]
    card_title: str | None = None
    summary: str | None = None


def builtin_plot_specs(*, link_box, fiber_box, demand, bitrate_groups,
                       lightpath, presentation=None) -> tuple[PlotSpec, ...]:
    """Bind the existing panel factories to the eleven stable built-in definitions."""
    specs = (
        PlotSpec("link_utilization_box", PLOT_CATEGORIES[0],
                 "Directional Link Utilization — Box Distribution", "Link Box",
                 "Distribution of reported directional-link utilization within each simulation.",
                 "Box", "%", link_box, card_title="Directional Link Utilization",
                 summary="Distribution across directional links."),
        PlotSpec("fiber_utilization_box", PLOT_CATEGORIES[0],
                 "Fiber Utilization Distribution (%)", "Fiber Util.",
                 "Distribution of individual fiber utilization; fibers and link directions stay separate.",
                 "Box", "%", fiber_box, card_title="Fiber Utilization",
                 summary="Individual fibers; directions kept separate."),
        PlotSpec("demand_capacity_tbps", PLOT_CATEGORIES[1],
                 "Satisfied vs Underprovisioned Capacity (Tbps)", "Capacity Tbps",
                 "Sum satisfied requested capacity (required minus deficit) and reported deficit "
                 "over valid directional demands.",
                 "Stacked Bar", "Tbps", lambda: demand("demand_capacity_tbps"),
                 card_title="Satisfied vs Underprovisioned",
                 summary="Satisfied requested capacity and deficit."),
        PlotSpec("demand_capacity_percent", PLOT_CATEGORIES[1],
                 "Satisfied vs Underprovisioned Capacity (%)", "Capacity %",
                 "Satisfied and underprovisioned shares of total required directional-demand capacity; "
                 "undefined when total required capacity is zero.",
                 "Stacked Bar", "%", lambda: demand("demand_capacity_percent"),
                 card_title="Satisfied vs Underprovisioned",
                 summary="Shares of total required capacity."),
        PlotSpec("demand_difference_gbps", PLOT_CATEGORIES[1],
                 "Allocated − Required Capacity per Demand (Gbps)", "Demand Δ Gbps",
                 "Distribution of allocated minus required capacity per directional demand: "
                 "positive surplus and negative shortfall.",
                 "Box", "Gbps", lambda: demand("demand_difference_gbps"),
                 card_title="Demand Capacity Difference",
                 summary="Allocated − required per demand."),
        PlotSpec("demand_difference_percent", PLOT_CATEGORIES[1],
                 "Allocated − Required Capacity per Demand (%)", "Demand Δ %",
                 "Distribution of 100 × (allocated − required) / required per directional demand; "
                 "zero-required demands are omitted.",
                 "Box", "%", lambda: demand("demand_difference_percent"),
                 card_title="Demand Capacity Difference",
                 summary="100 × (allocated − required) / required."),
        PlotSpec("lightpath_bitrate_groups", PLOT_CATEGORIES[2],
                 "Provisioned Working Lightpaths by Bitrate", "LP Bitrates",
                 "Count reported working lightpaths in [100,200), [200,350), [350,500), "
                 "[500,600] Gbps bands; includes inactive working paths and excludes backups.",
                 "Stacked Bar", "Lightpath count; bitrate bands in Gbps", bitrate_groups,
                 card_title="Provisioned Working Lightpaths",
                 summary="Counts by reported bitrate band (Gbps)."),
        PlotSpec("lightpath_length", PLOT_CATEGORIES[2],
                 "Path Length Distribution (km)", "Path Length",
                 "Distribution of reported route lengths for working lightpaths, including inactive "
                 "working paths and excluding backups.",
                 "Box", "km", lambda: lightpath("lightpath_length"),
                 card_title="Path Length", summary="Route lengths of working lightpaths."),
        PlotSpec("lightpath_gsnr", PLOT_CATEGORIES[2],
                 "GSNR Distribution (dB)", "GSNR",
                 "Reported GSNR of working lightpaths, including inactive working paths. "
                 "Missing GN values are omitted; single or nearly constant samples use a median marker.",
                 "Violin", "dB", lambda: lightpath("lightpath_gsnr"),
                 card_title="GSNR", summary="Reported GSNR of working lightpaths."),
        PlotSpec("lightpath_margin", PLOT_CATEGORIES[2],
                 "Operational GSNR Margin Distribution (dB)", "GSNR Margin",
                 "Signed reported operational GSNR margins for working lightpaths, including inactive "
                 "working paths. Missing values are omitted; single or nearly constant samples use a median marker.",
                 "Violin", "dB", lambda: lightpath("lightpath_margin"),
                 card_title="Operational GSNR Margin",
                 summary="Signed reported operational margins."),
        PlotSpec("lightpath_efficiency", PLOT_CATEGORIES[2],
                 "Allocated Spectrum Efficiency Distribution (bit/s/Hz)", "Spectrum Eff.",
                 "Working-lightpath bitrate divided by allocated spectrum bandwidth, including inactive "
                 "working paths; requires valid bitrate and positive bandwidth.",
                 "Box", "bit/s/Hz", lambda: lightpath("lightpath_efficiency"),
                 card_title="Allocated Spectrum Efficiency",
                 summary="Working-path bitrate / allocated bandwidth."),
    )

    if presentation is None:
        return specs
    from dataclasses import replace
    return tuple(replace(spec,
        title=presentation[spec.plot_id].gallery_title or spec.title,
        card_title=presentation[spec.plot_id].gallery_title or spec.card_title,
        description=presentation[spec.plot_id].gallery_description or spec.description,
        summary=presentation[spec.plot_id].gallery_description or spec.summary,
        units=(spec.units.replace('Gbps', presentation[spec.plot_id].unit)
               if spec.plot_id == 'lightpath_bitrate_groups' else presentation[spec.plot_id].unit or spec.units))
        for spec in specs)


def plot_catalog(builtins: Iterable[PlotSpec],
                 additional: Iterable[PlotSpec] = ()) -> dict[str, PlotSpec]:
    """Combine built-ins with future custom definitions without replacing stable IDs.

    A future provider can supply ordinary PlotSpecs through ``additional``; the
    gallery and tab lifecycle need no knowledge of how those definitions arise.
    """
    catalog = {}
    for definitions in (builtins, additional):
        for spec in definitions:
            if not spec.plot_id or spec.plot_id in catalog:
                raise ValueError(f"Empty or duplicate plot ID: {spec.plot_id!r}")
            catalog[spec.plot_id] = spec
    return catalog
