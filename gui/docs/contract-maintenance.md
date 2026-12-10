# Backend contract maintenance

MONet GUI uses the [backend contract](../../backend_contract.json) to build the
simulation form, invoke the Dockerized simulator and interpret its reports.
GUI 0.1.1 ships a bootstrap for backend v0.3.0. The Docker image is pinned by
digest in that file. Keep the [JSON Schema](../../backend_contract.schema.json)
with the source and bundled bootstrap.

| Contract section | What it describes |
| --- | --- |
| `schema_version`, `backend`, `docker` | Contract format, simulator release and image reference |
| `parameters` | Form fields, defaults, constraints and simulator arguments |
| `resources.topologies` | Topology IDs and graph files in the image |
| `result_profile`, `outputs` | Supported report format, paths and CSV field mappings |
| `plots` | Presentation options for built-in plots |

## Bind simulator arguments

The [argument builder](../src/monet_gui/application/simulation_config.py) passes
literal arguments to the image entry point. Positional bindings use contiguous,
zero-based `position` values. Named `option` bindings follow the positional
arguments in option-name order and use separate arguments or `--option=value`
according to `option_style`. Declare a binding only after checking that the
released entry point accepts it.

Supported parameter types are `choice`, `integer`, `boolean`, `string` and
`runtime_path`. A choice's `id` is the stored selection, `label` is the form
text and `token` is the exact argument sent to the backend. Set a choice
default by ID. Boolean parameters use explicit `true_token` and `false_token`
values. Check integer and string bounds against the CLI and the form. The v0.3.0
contract uses seven positional arguments, ending with `output_folder`, which
the GUI supplies as `/results/reports` inside the container. A runtime path has
no form control or default and requires an application-supplied value.
The positions are network, route set, K, route ordering, bitrate set, spectrum
allocation and output folder.

To add a spectrum allocation algorithm, append an entry with a unique ID and
token to `spectrum_allocation.choices`. Keep the CLI position and a valid default.
Exercise the released image with the new token and verify its reports against
the existing mappings and scientific providers. A compatible new token uses
the existing choice control. If adopting a different image, update the backend
release and image digest to reflect the actual simulator.

## Register a topology and its image resource

1. Include the graph and its corresponding traffic inputs in the backend image
   and verify that the simulator accepts the network token.
2. Add a choice to the parameter with `resource_ref: "topologies"`. An installed
   contract requires exactly one such choice parameter and a declared default.
3. Add a `resources.topologies` entry with the same `id`, a `backend_path` of
   `resources/topologies/<TOKEN>.json` relative to the image working directory,
   and `format: "monet-topology/1"`. The file stem must match the CLI token.
4. Verify extraction and graph validation with an empty cache. Run a simulation
   and confirm that Network and the applicable Gallery plots can resolve the
   saved run's topology and report identities.

Use a digest-pinned Docker reference, such as `registry/repository@sha256:<digest>`.
The general parser also accepts suitable version tags. Normal topology extraction
requires a digest, and the GUI includes no bundled graphs. The digest reference
selects the immutable image and scopes the cache. The
[extractor](../src/monet_gui/application/topology_resources.py) inspects the image
for its local image ID and working directory, copies the graph from a stopped
container and validates the graph before caching it. Network and Gallery share
this resource path. **More actions (⋯) → Retry Plot Resources** retries failures.

The [resolver](../src/monet_gui/application/topology_resolver.py) checks recorded
topology IDs and CLI tokens against the installed catalog. Contradictory or
unrecognized identities prevent resolution. Keep IDs and tokens stable for the
same topology and check the effect of catalog changes on saved runs. Display
labels can change independently of these identities.

## Map reports and preserve their meaning

The parser supports result profiles `monet-reports/0.2.1`,
`monet-reports/mapped-1` and `monet-reports/0.3.0`. Keep each declared output
`schema_version` consistent with the result profile. Give each output a stable
`id`, a safe relative `path` and a `format` of `text` or `csv`. When used,
`key` lists source column names. CSV outputs in the mapped profiles require a
`mapping` with `version: "monet-fields/1"`, a `profile` and field definitions.

A [field definition](../src/monet_gui/report_mapping.py) maps a stable semantic
`id` to an exact source `column`. Declare its `type` (string, integer, decimal
or boolean), `unit`, `description`, `required` flag and `semantic_version`.
Use `missing_tokens` for explicitly missing values. If a column is renamed
without changing what it measures, keep the semantic ID and update the
`column` and any affected `key` entries. The demand provider, for example,
consumes `required_capacity_gbps` as a decimal in Gbps. A header rename can
keep that ID and type if the values still represent the same capacity in Gbps.
Check the mapping against real CSV headers and rows, including missing values
and valid empty populations.

The [report reader](../src/monet_gui/application/result_reader.py) requires a
readable, nonempty `summary.txt` for new runs. With the v0.3.0 profile it also
checks structure for the eight mandatory top-level CSVs using their declared
paths and mappings. The per-node device family is outside this completion
check. A separate [scientific admission check](../src/monet_gui/application/normalized_reports.py)
evaluates report interpretation and topology before data can contribute to
plots. It applies release-specific v0.3.0 checks only when the recorded image,
invocation, topology and report definitions establish the supported release
context. Other runs can qualify through compatible report definitions and
topology. Providers check consumed field types and units and can require a
field semantic version. The mapping profile and semantic version strings describe
meaning. An unfamiliar string alone does not reject a report whose
interpretation is otherwise supported. Coordinate changes in scientific
meaning with GUI maintainers.

## Configure existing plot presentation

Use the `presentation` object for the built-in plot ID. Supported settings
include Gallery titles and descriptions, figure and axis labels, unit labels,
legend labels, tooltips, details and grid visibility. Some plot types also
accept population, percentage or density text. The
[presentation validator](../src/monet_gui/plot_presentation_config.py) defines
the accepted options and legend shapes for each plot. Preserve population
definitions, the distinction between observed extrema and 1.5×IQR whiskers,
and the distinction between density and observation counts.

Keep labels consistent with the actual data. Changing a displayed unit does
not convert values. A new report profile, resource format, field type,
runtime path, scientific metric, unit conversion, population rule or plot type
can require GUI implementation. The contract has no executable formulas or
plugin mechanism. The [plot registry](../src/monet_gui/ui/plot_registry.py)
defines the available plot types and their implementations.

## Validate a revision

Check the candidate against the repository JSON Schema using a Draft 2020-12
validator and load it with the installed GUI parser. Startup uses the Python
checks, including the topology binding requirement. From the checkout root
with the GUI installed:

```bash
python -c "from pathlib import Path; from monet_gui.backend_contract import load_contract; c = load_contract(Path('backend_contract.json').resolve(), require_topology=True); print(c.revision)"
```

The [parser](../src/monet_gui/backend_contract.py) checks supported versions,
argument and resource bindings, output definitions and plot presentation. The
revision is a hash of canonical JSON content. Whitespace or key order alone
does not change it. Changing a description can trigger an update even if the
backend release and Docker reference stay the same.

Exercise the actual simulator, topology loading, saved-run compatibility and
affected plots/exports with the intended GUI version. Passing the schema and
parser checks establishes definition compatibility. CLI behavior, resource
contents and scientific meaning need separate verification. The native
artifact collector checks the v0.3.0 bootstrap catalog and bundle resources.
Review those checks when intentionally changing the bundled catalog.

## Publish, update and roll back

1. Make the tested image available at its pinned digest before publishing the
   validated contract. The existing GUI fetches the root `backend_contract.json`
   from the [official HTTPS endpoint](https://raw.githubusercontent.com/MirkoZETA/monet-rcsa-exercise-tool/master/backend_contract.json),
   configured by `REMOTE_CONTRACT_SOURCE` in
   [startup_check.py](../src/monet_gui/ui/startup_check.py). Serve the contract
   directly as UTF-8 JSON, without redirects or compression, within the 1 MiB
   limit. Clients validate it with their installed code.
2. Detection runs in the background. It compares revisions and leaves the active
   contract in use when retrieval or validation fails. A different valid revision
   prompts the user to continue with the current contract or choose **Update**.
   Update refetches the selected revision, checks or prepares its image, saves
   the current contract as `previous.json`, atomically replaces `active.json`
   and requests a restart. A changed candidate or active revision can require a
   fresh check. See [contract detection](../src/monet_gui/application/contract_detection.py)
   and [contract storage](../src/monet_gui/contract_storage.py).
3. To restore the update channel, publish the last known compatible contract at
   the same endpoint. An installation that already activated the newer revision
   still needs an explicit update or local rollback. After a startup or restart
   failure, **Revert to Previous Backend** is offered if a different, valid
   previous contract is available. The previous image must be available locally
   because rollback does not pull it. A successful rollback restores
   `active.json` and requests restart while retaining `previous.json`.

Test the update sequence with disposable application data before publishing.
Check Continue, Update, failed image preparation, restart, and rollback. Also
check invalid-file recovery. If the active file is invalid, startup offers to
back up invalid files and recover from the bundled contract after checking its
image. An invalid previous file can be archived explicitly to re-enable updates
while the valid active contract stays in use.

On first startup the GUI initializes `active.json` from the validated
bootstrap. Upgrading the application keeps the stored active contract.
The `MONet GUI/contracts` directory lives below `LOCALAPPDATA` on Windows,
`XDG_DATA_HOME` (default `~/.local/share`) on Linux and
`~/Library/Application Support` on macOS. Saved simulations live separately
under Documents. Contract changes preserve saved files. A saved run still needs
compatible report mappings and topology under the selected contract.
