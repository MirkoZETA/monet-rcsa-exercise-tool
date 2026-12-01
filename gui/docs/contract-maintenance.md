# Backend contract maintenance

The production [contract](../../backend_contract.json) and
[JSON Schema](../../backend_contract.schema.json) target backend **v0.3.0** with
allocation algorithms, a contract-defined network catalog and eleven built-in plots. The image
is pinned to
`ghcr.io/mirkozeta/monet-rcsa-exercise-tool@sha256:f5cb51337be68bd80f968947f0613e461a490dca5f166392842cd0317d452b83`.
This guide describes existing GUI capabilities. Backend changes must be implemented
and verified in the backend before advertising them through a contract.

## Contract scope and validation

The contract declares accepted parameters/CLI bindings, report
mappings, resource identities and supported presentation text.
Python remains responsible for scientific populations, calculations,
statistics, rendering and interaction. The contract cannot define
executable formulas, plugins or arbitrary plot types.

[backend_contract.py](../src/monet_gui/backend_contract.py) validates definitions;
[report_mapping.py](../src/monet_gui/report_mapping.py) validates field metadata.
Use the actual installed parser as well as schema checks. From the repository
root with the GUI environment installed:

```bash
python -c "from pathlib import Path; from monet_gui.backend_contract import load_contract; c=load_contract(Path('backend_contract.json').resolve()); print(c.revision)"
```

The revision is a canonical JSON content hash, not the backend release string or
raw file SHA-256. Editing metadata changes revision even if the image is unchanged.
Keep stable parameter/topology/semantic field IDs when their meaning is unchanged.

## Add an accepted allocation algorithm

1. Verify that a released backend image accepts the new spectrum-allocation CLI
   token and still emits compatible report semantics.
2. Add a unique `id`, `label`, `token` to the `spectrum_allocation` parameter's
   `choices`; retain a valid default and CLI position. The dynamic form and
   [argv builder](../src/monet_gui/application/simulation_config.py) use those
   definitions rather than a new Python algorithm selector.
3. Update backend release/image to a verified digest when adopting new backend
   behavior. Exercise its CLI/output and affected provider tests. Review intentional
   five-algorithm assertions in tests and the artifact collector when expanding
   the catalog; do not simply bypass them.

A new algorithm with unchanged accepted CLI/report semantics can use the existing
GUI implementation. Unsupported options or changed scientific semantics require
explicit backend/GUI work, not just a new label.

## Add a topology and its image resource

The image must contain the real topology and corresponding demand inputs; their
availability/CLI meaning is a backend responsibility. Register one matching
network choice (`id`, display `label`, backend `token`) and
`resources.topologies` entry (`id`, `backend_path`, `format`). Current paths are
`resources/topologies/<TOKEN>.json` relative to the image working directory,
with format `monet-topology/1`; the token and filename must agree.

[TopologyResolver](../src/monet_gui/application/topology_resolver.py) resolves
contract IDs and saved-run CLI/provenance identities. It rejects unknown or
conflicting identities rather than guessing from display names.
[DockerTopologyResources](../src/monet_gui/application/topology_resources.py)
first tries a validated image-scoped cache.
A missing resource is prepared by the existing background worker from the
installed digest-pinned image, using bounded Docker extraction and validation.
There is no arbitrary HTTP graph download. Network and Gallery use this same
resource mechanism; Retry Plot Resources explicitly retries failures.

The GUI bundles no backend topology JSON or fallback manifest. Add compatible
resources to the backend image and catalog, not to GUI package data. Graph format changes, new coordinate meanings or
unsupported identity semantics need Python implementation/verification. Adding
a compatible graph to the contract does not authorize silently combining it
with another topology's node/link records.

## Report mappings and scientific meaning

CSV outputs declare a safe relative path, schema version, optional key and mapping:
`version`, `profile`, and fields with semantic `id`, source `column`, `type`,
`unit`, `description`, `required`, `semantic_version`, plus declared
`missing_tokens` where appropriate. Supported field types are string, integer,
decimal and boolean. Map a renamed column to the **same semantic ID only when its
meaning, unit and type remain compatible**; adjust output keys if source names
change. Update real fixture/header evidence, not fabricated report values.

[NormalizedReports](../src/monet_gui/application/normalized_reports.py) converts
values lazily and caches them. Providers require known semantic type/unit
signatures and, where specified, semantic versions. Missing/unknown required
columns, malformed required cells and incompatible identities produce nonfatal
per-run diagnostics/exclusion; they are not zero-valued observations. Declared
missing tokens remain subject to each scientific population's rules. A new
profile, type, metric, unit conversion or calculation requires Python/schema
work and scientific tests. Unknown report schemas are not silently interpreted.

Descriptions are editable metadata. **Displayed unit labels do not convert data.**
Changing `%` to another label does not rescale numeric values; changing a mapped
field's actual unit can invalidate a provider signature. Keep report meaning
separate from wording and preserve truthful populations/units.

## Presentation for the existing eleven plots

Use each plot's validated `presentation` object. Supported properties are defined
in [plot_presentation_config.py](../src/monet_gui/plot_presentation_config.py):
`gallery_title`, `gallery_description`, `figure_title`, `x_label`, `y_label`,
`unit`, `legend_labels`, `tooltip_text`, `details_text`, `show_grid` and the
plot-specific `population_text`, `percentage_text`, `density_text`.

Legend shapes/keys depend on the plot: box legends retain four scientific entries;
demand-capacity legends have two entries; violin legends use named entries
`density`, `median`, `extrema`, `fallback` and margin-only `zero_margin`.
Preserve interval/count definitions, the distinction between observed extrema
and 1.5×IQR whiskers, and density versus observation-count explanations.
Presentation strings must remain scientifically accurate; they do not redefine
populations, calculations or artists. Unknown properties/plot IDs are rejected.

The [registry](../src/monet_gui/ui/plot_registry.py) contains the eleven installed
plot types. Adding another plot type or changing scientific rendering requires
Python implementation and corresponding live/detached-export tests. Contract
metadata alone cannot create it.

## Prepare a compatible contract revision

1. Validate JSON with the installed semantic validator and review schema support,
   defaults/argv, immutable image identity, resource paths and field meaning.
2. Verify required image resources and real report fixtures. Run affected
   contract, topology, typed-provider and presentation/export tests. Review fixed
   catalog guards if algorithm/topology counts intentionally change. No scientific
   conversion or compatibility claim follows from validation alone.
3. Keep the repository-root contract/schema for source startup and bundle seed
   files for frozen startup. Initial bootstrap copies a validated seed only when
   no active contract exists. A rebuild never silently replaces a saved active
   contract. Saved runs retain their own identities/report provenance.
4. Before any production update channel, test in disposable application data.
   Use a valid metadata-only candidate with unchanged schema/image/profile/CLI.
   Confirm notification and Continue leave current bytes unchanged; Update must
   validate the candidate, prepare the pinned image, atomically activate it with
   previous-contract handling and restart the actual application. Test failed
   preparation/write, rollback and invalid-active recovery while keeping a saved
   results sentinel unchanged.

Existing bounded HTTPS detection lives in
[contract_detection.py](../src/monet_gui/application/contract_detection.py);
[startup](../src/monet_gui/ui/startup_check.py) owns Update/Continue decisions,
image preparation and restart requests. [contract_storage.py](../src/monet_gui/contract_storage.py)
implements activation, rollback and explicit recovery; originals are preserved
when recovering invalid records. The official source is the direct HTTPS contract
on the public repository's master branch, configured by `REMOTE_CONTRACT_SOURCE`
in startup. Retrieval stays asynchronous, bounded and optional; failure continues
with the local contract. Detection does not activate or prepare a candidate image.

Active contracts live under the user's MONet GUI application-data `contracts`
directory (LOCALAPPDATA on Windows, XDG data on Linux, Application Support on
macOS). Simulation results remain separately in the actual Documents folder.
Use the [quickstart](../README.md) and
[packaging guidance](../packaging/README.md) for user and build workflows.

The [licensing scope](../LICENSING.md) covers the original GUI and
root contract/schema contributions under GPL-3.0-only; the existing
backend retains its MIT license. The
[third-party notices](../THIRD_PARTY_NOTICES.md) document third-party
dependencies, resource licensing and outstanding distribution considerations.

## Official remote update channel

`startup_check.py` configures `RemoteContractSource` with
`https://raw.githubusercontent.com/MirkoZETA/monet-rcsa-exercise-tool/master/backend_contract.json`
and the existing five-second timeout. There is no user-editable URL or polling.
The endpoint serves the root contract published on the public
repository's master branch. A temporary 404, offline/DNS/timeout, incomplete response or
invalid/unsupported contract is diagnostic information, not a local startup failure.
The bundled bootstrap, active and previous contracts remain available offline.

The existing reader requires a final absolute HTTPS URL, no credentials/fragment
or redirects, identity encoding and at most 1 MiB. After detecting a compatible
revision, Continue keeps the current contract/image. Update re-fetches the selected
revision, validates it, prepares/verifies the digest-pinned image, preserves the
previous contract, atomically activates and requests restart. Rollback restores
the previous contract/image through the existing local-image checks. Failures do
not authorize candidate activation. No silent upgrade occurs. A usable local
contract/image/cache permits offline startup; missing images/resources still need
Docker and may need network access. Future compatible configuration changes can
use this channel; new scientific meanings or unsupported schemas require GUI work.

Before publishing any future revision, perform the isolated lifecycle checks above.
Never advertise an image/resource/report capability not verified in the backend.
