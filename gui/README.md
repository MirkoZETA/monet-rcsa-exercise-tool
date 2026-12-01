# MONet GUI

MONet GUI **0.1.0** is an educational PyQt6 desktop interface for MONet backend
**v0.3.0**. It runs simulations through Docker, retains their results and compares
them through Network inspection and eleven scientific plots.

## Install and start

Use a reviewed package for your platform: Windows x86_64, Linux x86_64, macOS
Apple Silicon arm64 or macOS Intel x86_64. Extract Windows/Linux packages and keep
the entire application folder together; do not move only the executable away
from `_internal`. On macOS keep the complete `.app` bundle. Linux builds require
a compatible host system; one successful host build does not guarantee every
distribution. Native build instructions and qualification limits are in the
[packaging guide](packaging/README.md).

Install and start Docker Desktop using Linux containers on Windows/macOS, or a
Linux Docker Engine accessible through the current user's Docker CLI/socket.
Docker is not bundled. Startup checks the engine and the contract's pinned image;
obtaining an absent image needs network access. Launch the executable/app and
wait for startup checks before opening **New Simulation**.

For source development, use a complete checkout containing the root contract and
schema, Python 3.12–3.13 and an isolated virtual environment. From the repository
root, install with `python -m pip install -e ./gui`, then run
`python -m monet_gui`. A standalone wheel without the root contract/schema is not
the supported source layout.

## Run, retain and reload

1. Choose **New Simulation**, a name and the simulation parameters. Allocation
   choices are First Fit, Best Fit, Random Fit, Least Used and Most Used.
   The active backend contract supplies available network choices and defaults; the backend still owns their scientific meaning.
2. Submit the simulation. Its bottom-table row advances through Queued/Running to
   Completed or Failed. You can submit more work while the GUI remains responsive.
   Only successfully completed runs have an enabled **View** checkbox.
3. Results are saved automatically in the operating system's Documents folder,
   `MONet GUI/results`; there is no separate Save Results action. **Add Existing
   Run** reloads a completed saved-run directory. Keep its metadata and reports
   together. View checkboxes hide/show runs; names, colors and visibility are
   session appearance settings, not changes to scientific report files.

## Inspect and compare

**Network** has one shared view: Topology browses resources, Single Run inspects
one selected simulation, Compare uses a baseline and compatible same-topology
target, and Multi Run inspects visible simulations matching the chosen topology.
Hover for quick information and select a node/link for Inspector details. A
simulation's View checkbox controls its availability; comparison never silently
combines different topology identities.

**New Plot** opens the Gallery. Its eleven built-ins are:

| Plot | Unit/view |
| --- | --- |
| Directional link utilization distribution | %; box |
| Fiber utilization distribution | %; box |
| Satisfied vs underprovisioned requested capacity | Tbps; stacked bar |
| Satisfied vs underprovisioned requested capacity | %; stacked bar |
| Allocated minus required per demand | Gbps; box |
| Allocated minus required per demand | %; box |
| Provisioned working lightpaths by bitrate interval | Count; stacked bar |
| Path length distribution | km; box |
| GSNR distribution | dB; violin |
| Operational GSNR margin distribution | dB; violin |
| Allocated spectrum efficiency distribution | bit/s/Hz; box |

Scientific hover and Details explain populations, missing values and identities.
Plots use each run's own compatible topology/report data; report validity and
population requirements can exclude a run with an explanation. Box whiskers use
1.5×IQR, not absolute observed minimum/maximum.

With a built-in scientific plot active, **Export** offers SVG (default), PDF and
PNG (300 DPI default), filename/location and figure-size choices. Detached export
uses prepared scientific data and excludes Qt widgets; it preserves the live
plot. Network export is not supported by this action.

## Common problems

- **Docker unavailable or image preparation failed:** start the engine, check CLI
  access/Linux-container mode and image/network access, inspect **View Error**,
  then Retry. Windows Explorer may need restarting after a Docker PATH change.
- **Simulation failed:** use **More actions → Simulation Diagnostics** and the
  saved run's logs; failed/incomplete runs are not scientific saved results.
- **Topology/plot resource unavailable:** use **More actions → Retry Plot
  Resources** after fixing image/engine access. Incompatible report fields produce
  nonfatal diagnostics rather than invented values.
- **Stored contract invalid:** use the explicit recovery/rollback offered at
  startup. Originals are preserved; rebuilding the app does not reset the active
  contract. Do not delete configuration or saved results to repair a startup.
- **Results/export path rejected:** choose a writable location outside the app,
  checkout and environment. Results use the actual Documents known folder, which
  can be redirected. Keep complete saved-run directories when moving them.
- **macOS launch restricted:** current builds use development signatures, without
  production notarization. Gatekeeper acceptance, older macOS versions and
  interactive Mac Docker Desktop behavior are not established by CI probes.

Topology data is not bundled with the GUI. The selected contract identifies resources
in its digest-pinned Docker image. Missing resources are prepared asynchronously
and retained in an image-scoped local cache. Docker must be available for first
use of an uncached resource. Existing active contracts are not silently replaced
by a new bootstrap; use the explicit update/recovery lifecycle.

The bundled bootstrap contract supports first startup. At startup the GUI checks
[the official contract source](https://raw.githubusercontent.com/MirkoZETA/monet-rcsa-exercise-tool/master/backend_contract.json)
asynchronously. A compatible update offers **Update** or **Continue**; updates
are never silently activated. Update prepares the required pinned Docker image,
retains the previous contract for rollback and restarts the GUI. Unavailable
or invalid remote data leaves the local contract usable. Internet is not required
on every startup when the local contract, image and needed resources already exist.
Compatible contract updates can configure supported backend changes; arbitrary
new semantics may still require GUI changes. See the
[contract maintenance guide](docs/contract-maintenance.md).
Original GUI contributions are licensed under GPL-3.0-only.
The [licensing scope](LICENSING.md) includes the root
contract/schema contributions. The existing backend remains
MIT-licensed.
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) documents third-party
dependencies and resource licensing, including the identified SNDlib asset issue.
Before distributing frozen binaries, review applicable third-party notices,
corresponding-source obligations and user replacement/rebuild rights.
A successful build or generated notice inventory does not by itself
establish compliance.
