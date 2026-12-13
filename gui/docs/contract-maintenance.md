# Backend contract maintenance

Use this guide when releasing a MONet simulator build or changing an option,
topology or report used by MONet GUI. The [backend contract](../../backend_contract.json)
tells the desktop app which image to run, which arguments to pass and how to
read its results. Routine compatible updates use the startup contract update
and require no GUI rebuild.

## Routine update

1. **Start from the currently published contract.** Compare it with the
   released simulator. Update `backend.release` and `docker.image` when
   adopting a new image. Use that release's immutable image digest.
   Change `parameters`, `resources.topologies` or `outputs` only where
   the simulator interface actually changes. An internal change with no
   new image to adopt and no interface change needs no contract edit.
2. **Check the candidate before publishing.** Validate the JSON against
   the schema and the installed GUI parser. With disposable data, run a
   representative simulation and try each new option or topology you
   intend to expose. Open the network view and an affected plot, check the
   report meanings and reopen a representative older run if compatibility
   could be affected. See [Test a candidate](#test-a-candidate).
3. **Publish the image first, then the contract.** Check that the release's
   registry tag resolves to the digest in the verified contract. Publish that
   contract at the [endpoint the GUI checks](https://raw.githubusercontent.com/MirkoZETA/monet-rcsa-exercise-tool/master/backend_contract.json).
   If a source tag triggers the image build, publish the contract with the new
   digest once the image is available and verified.
   From a disposable installation with the previous contract, check that
   startup offers the expected update and that the GUI starts with the new
   contract after you choose **Update** and it restarts. Keep the last known
   compatible contract and image available for [recovery](#recover-from-an-incompatible-update).

New choices, topology resources and equivalent CSV mappings generally work
with the installed GUI. A new binding, report or resource format, field
meaning or unit conversion may require a GUI update. Refresh the bundled
bootstrap when fresh installations should start with the newer image before
checking for updates. MONet GUI v0.1.2 bundles the published v0.3.1 contract,
which added Lithuania (10 nodes) and USA (75 nodes) without changing the report
mappings.

## Add an algorithm

Add a choice to `spectrum_allocation.choices` with a unique `id`, a
student-facing `label` and the exact CLI `token` accepted by the image.
For example, the existing First Fit entry has ID `first_fit` and token
`"1"`. Keep the parameter's CLI binding and default unless the intended
interface changes. Test the new token and inspect its reports.

## Add a topology

1. Include the graph and its corresponding traffic demands in the released
   image. Confirm the simulator accepts the network token and finds both files.
2. Add the choice to the network parameter, which has
   `resource_ref: "topologies"`. For example, Lithuania uses ID
   `lithuania_10` and token `Lithuania-10nodes`. Keep that parameter's
   valid default and the IDs and tokens of existing topologies.
3. Add a `resources.topologies` entry with the same ID, format
   `monet-topology/1` and a path relative to the image's working directory.
   Lithuania uses `resources/topologies/Lithuania-10nodes.json`. The
   filename stem must match the CLI token.
4. Start from an empty topology cache. Open the new map, run a simulation
   and check that its saved result opens in Network and the relevant plots.

## Update report mappings

Use `outputs` to describe a compatible file move or column rename. Keep the
output and semantic field IDs, types, units and meanings stable. For example,
if a column is renamed but still measures requested capacity in Gbps,
keep `required_capacity_gbps` as a decimal in Gbps and change its `column`
and any affected `key` entries. Check the real headers and rows, including
missing values and reports with a valid empty population. Preserve the table
population, definitions and relationships on which the plots rely.

Changing what a field measures needs a separate GUI compatibility review.
For supported Inspector metrics, the mapped field's `description` can add a
short note to the existing tooltip. Keep that note consistent with the metric's
meaning and unit.

## Test a candidate

Validate against [the JSON Schema](../../backend_contract.schema.json) with a
Draft 2020-12 validator. Then check the installed GUI parser. With the GUI
[installed from source](../packaging/README.md#run-from-source), pass the path
to your candidate file:

```sh
python -c "from pathlib import Path; import sys; from monet_gui.backend_contract import load_contract; print(load_contract(Path(sys.argv[1]).resolve(), require_topology=True).revision)" candidate.json
```

For an unpublished candidate, use a disposable desktop account with its own
settings and Documents folder. Open MONet GUI once to initialize its store,
then close it and copy the candidate over the disposable account's
`MONet GUI/contracts/active.json`. The store is under `LOCALAPPDATA`
on Windows, `XDG_DATA_HOME` (usually `~/.local/share`) on Linux and
`~/Library/Application Support` on macOS. Reopen the app and choose
**Continue with Current Contract** if it offers the published revision.
Check the image, the run's completion and report admission, and the affected
map or plot. Copy an older run's entire folder into the test results directory
to check reopening it. These checks complement the schema and parser checks
by exercising the actual simulator and its data.

## Recover from an incompatible update

To withdraw the update, publish the last known compatible contract at the
same endpoint. An installation that already activated the newer contract can
choose **Update** when offered the restored contract. If startup or restart
fails, use **Revert to Previous Backend** when available. That action needs the
previous image to be present locally. If the stored contract itself is invalid,
use the startup recovery action to back it up and restore the bundled
configuration. Keep saved runs intact. Older runs can be reopened when their
reports and topology are compatible with the selected contract. After rollback,
runs from a newly added topology remain saved. Viewing them requires a contract
with that topology.

## Reference

### CLI and topology bindings

The v0.3.0 and v0.3.1 contracts use seven positional arguments in order:
network, route set, K, route ordering, bitrate set, spectrum allocation and
output folder. The GUI supplies `/results/reports` as the `runtime_path`.
Positional bindings use consecutive zero-based positions. Named `option`
bindings follow positional arguments in option-name order and use separate
arguments or `--option=value` as specified by `option_style`.

Supported parameter types are `choice`, `integer`, `boolean`, `string`
and `runtime_path`. Choice defaults use IDs. Booleans require
`true_token` and `false_token`. A runtime path has no form control or
default and requires an application-supplied value. Check integer and string
bounds against the CLI and the form. See the [argument builder](../src/monet_gui/application/simulation_config.py).

The GUI requires exactly one topology choice parameter with a valid default.
The image digest identifies the topology cache. Maps are extracted from that
image on first use. **More actions (⋯) → Retry Plot Resources** retries
resource preparation. Saved runs store a topology ID or token, so verify their
compatibility if either identity or graph data changes. Display labels can
change independently.

### Reports and plots

Keep each output's `schema_version` consistent with the `result_profile`.
Supported profiles are `monet-reports/0.2.1`, `monet-reports/mapped-1` and
`monet-reports/0.3.0`. Use a stable output `id`, a safe relative `path`
and `format` of `text` or `csv`. When used, `key` lists source column
names. Mapped CSVs require a `mapping` with version `monet-fields/1`, a
`profile` and field definitions. Specify each field's `id`, `column`,
`type` (string, integer, decimal or boolean), `unit`, `description`,
`required` flag and `semantic_version`. Use `missing_tokens` for explicitly
missing values.

New runs need a nonempty `summary.txt`. The v0.3.0 report profile also
checks eight required top-level CSVs for completion. Scientific admission
then checks report interpretation and topology before viewing or plotting.
The GUI applies the release-specific v0.3.0 scientific rules only when the
recorded image, invocation and topology establish that context. Other runs can
pass compatible-field and report-period checks. Providers check types and
units and can require a particular field semantic version. See the
[report reader](../src/monet_gui/application/result_reader.py) and
[scientific admission code](../src/monet_gui/application/normalized_reports.py).

The `plots` section can adjust existing titles, axis and legend labels,
tooltips, grid, and other supported presentation options. Keep labels aligned
with units and populations, including the distinction between observed extrema
and 1.5×IQR whiskers, and between density and counts. Use the
[presentation validator](../src/monet_gui/plot_presentation_config.py) for
supported options. New metrics, conversions and plot types require code.

### Update transport and storage

Serve the contract as UTF-8 JSON, without redirects or compression and within
1 MiB. The GUI hashes canonical JSON to compare revisions. A descriptive edit
can prompt an update, while whitespace and key order alone have no effect.
If retrieval or validation fails, users keep using their active contract.

**Update** fetches the selected revision again and prepares the pinned image.
Only then does it save `previous.json`, replace `active.json` and request a
restart. A candidate or active revision that changed during the prompt
requires a fresh check. Rollback uses the locally available previous image
and keeps the previous contract for recovery. If only the previous file is
invalid, startup can archive that file while retaining the valid active
contract. Saved runs live separately under Documents. See
[contract detection](../src/monet_gui/application/contract_detection.py)
and [contract storage](../src/monet_gui/contract_storage.py).
