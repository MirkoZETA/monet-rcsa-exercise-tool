# MONet GUI

MONet GUI **0.1.1** is an educational PyQt6 desktop interface for MONet backend
**v0.3.0**. It runs simulations through Docker, retains their results and compares
them through Network inspection and eleven scientific plots.

## Install and start

Choose the package for your platform and architecture. Packages are available
for Windows x86_64, Linux x86_64, macOS Apple Silicon arm64 and macOS Intel
x86_64. On Linux, extract the package and keep the executable and `_internal`
together. On macOS, keep the complete `.app` bundle. The Linux package targets
Ubuntu 24.04 x86_64. Compatibility with other distributions depends on their
system libraries. See the [packaging guide](packaging/README.md).

On Windows 10 version 1809 or later or Windows 11 x86_64, run
`MONet-GUI-0.1.1-windows-x86_64-Setup.exe`. If Microsoft Visual C++
Redistributable x64 version 14.52.37025.0 or later is needed, Setup asks before
downloading it directly from Microsoft. Follow Microsoft's interactive setup
and any administrator prompt. If a restart is required, restart Windows and
run MONet GUI Setup again. For offline installation, install the Microsoft
prerequisite first using a copy obtained from Microsoft's download site.
[Microsoft x64 Redistributable](https://aka.ms/vc14/vc_redist.x64.exe)

Open **MONet GUI** from the Start menu or the optional desktop shortcut.
Use Windows Settings to uninstall MONet GUI. Settings, saved simulations and
exported files stay in their existing locations.

Install and start Docker Desktop using Linux containers on Windows/macOS, or a
Linux Docker Engine accessible through the current user's Docker CLI/socket.
Docker is not bundled. Startup checks the engine and the contract's pinned image;
obtaining an absent image needs network access. Launch the executable/app and
wait for startup checks before choosing **+ New Simulation**.

For source development, use a complete checkout containing the root contract and
schema, Python 3.12–3.13 and an isolated virtual environment. From the repository
root, install with `python -m pip install -e ./gui`, then run
`python -m monet_gui`. A standalone wheel without the root contract/schema is not
the supported source layout.

## Run, retain and reload

1. Choose **+ New Simulation**, a name and the simulation parameters. Allocation
   choices are First Fit, Best Fit, Random Fit, Least Used and Most Used.
   The active backend contract supplies the network choices and defaults.
2. Submit the simulation. You can submit more work while the GUI runs or
   validates a job. Completed and imported runs go through scientific validation
   before **View** becomes available.
3. To stop a job, select one queued or running row in **Active Simulations**,
   click **Cancel Selected**, and confirm. A queued job is removed from the queue.
   A running job shows **Cancelling** until it finishes stopping. If Docker
   cleanup cannot be confirmed, the row shows **Failed** and **Simulation
   Diagnostics** shows the details. Wait for active jobs or cancellation to
   finish before closing the GUI.
4. Results are saved automatically in the operating system's Documents folder,
   `MONet GUI/results`; there is no separate Save Results action. **Add Existing
   Run** shows the saved display name and original Run ID. Older runs without a
   saved display name use their Run ID. Keep the whole directory together when
   moving a run so its reports, metadata and saved display name travel with it.

Display names edited while a job is queued or running are saved when it
completes. Editing a completed run saves its name immediately in
`appearance.json`. If the name is already active when you reload a run, you can
choose a name for this session and keep the stored name. Colors and View
checkboxes are session settings. If a name cannot be saved, the GUI reports the
failure and the completed result stays available.

Cancelled simulations keep any partial reports and logs they wrote. **Remove
Selected** removes the row from the active list and keeps its files on disk.
**Add Existing Run** lets you select a saved run with completed metadata.
A forced application exit can leave a simulation container
running in Docker. The run's `run.json` records its Docker container identity
when available.

## Validate saved results

**Validating** means the GUI is checking report content and topology. **Invalid
Data** identifies a confirmed problem with the reports. **Validation Deferred**
means the GUI cannot establish compatibility or a required resource is
unavailable. **View** is disabled in all three states. Double-click the status
to read the reason. If topology preparation is pending, validation resumes when
it succeeds. After repairing files, remove the active row and add the run again.

Older runs with supported report fields and matching topology can pass
compatible validation even when their backend provenance differs. The
**Completed** status details show the validation scope. Keep the saved
directory in place while viewing it. If files are changed or replaced, reload
the run to validate that copy before viewing or exporting again.

## Inspect and compare

**Network** offers four modes. **Topology** browses graphs. **Single Run**
inspects a selected simulation. **Compare** uses a baseline and a compatible
target on the same topology. **Multi-Run** inspects visible simulations that
match the selected topology.
Hover for quick information and select a node/link for Inspector details. A
simulation's **View** checkbox controls its availability.

Use **Color Palette** in Single Run or Multi-Run to set each mode's palette.
Single Run defaults to Oranges and Multi-Run to Cividis. In Multi-Run, a valid
zero spread uses the first color in the legend. At positive spread a gray dot
marks a tied maximum. Missing values have their own map symbols.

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

Scientific hover and **Details** explain populations, missing values and
identities. Individual plots can explain why a run lacks the required data.
Box whiskers use 1.5×IQR. Use **Appearance** on a built-in plot to choose
simulation colors or a common plot color and toggle its grid or legend.
Preferences are saved per plot type. **Reset Appearance** restores its defaults.

With a built-in scientific plot active, **Export** offers SVG (default), PDF and
PNG (300 DPI default), filename/location and figure-size choices. The exported
figure uses the plot's current appearance. Export preserves the live plot and
adds a numeric suffix if the filename is already in use. If the run changes
while the export dialog is open, reload the run and reopen **Export**.

## Common problems

- **Docker unavailable or image preparation failed:** start the engine, check CLI
  access/Linux-container mode and image/network access, inspect **View Error**,
  then Retry. Windows Explorer may need restarting after a Docker PATH change.
- **Simulation failed:** open **More actions (⋯) → Simulation Diagnostics** and check the
  saved run's logs; failed/incomplete runs are not scientific saved results.
- **Topology/plot resource unavailable:** use **More actions (⋯) → Retry Plot
  Resources** after fixing image/engine access. Incompatible report fields produce
  nonfatal diagnostics rather than invented values.
- **Stored contract invalid:** use the explicit recovery/rollback offered at
  startup. Originals are preserved; rebuilding the app does not reset the active
  contract. Do not delete configuration or saved results to repair a startup.
- **Linux launch aborts with `xsettings` and `antialiasing`:** Qt can load GTK
  while starting under a Wayland session. If the launch inherits incompatible
  GNOME schemas from the VS Code Snap, MONet GUI defaults to the generic Qt
  platform theme for that process. An explicit `QT_QPA_PLATFORMTHEME` setting
  takes precedence. For older builds or other launchers, start from a regular
  desktop terminal or prefix the launch command with `QT_QPA_PLATFORMTHEME=generic`.
  For example, use `QT_QPA_PLATFORMTHEME=generic .venv/bin/python -m monet_gui`
  from source or `QT_QPA_PLATFORMTHEME=generic ./MONet-GUI-Linux` from the
  extracted Linux distribution.
- **Results/export path rejected:** choose a writable location outside the app,
  checkout and environment. Results use the actual Documents known folder, which
  can be redirected. Keep complete saved-run directories when moving them.
- **macOS launch restricted:** the packages are ad-hoc signed and are not
  notarized. Gatekeeper may restrict launch. Compatibility with older macOS
  versions and interactive Docker Desktop use has limited verification.

Topology data is not bundled with the GUI. The selected contract identifies resources
in its digest-pinned Docker image. Missing resources are prepared asynchronously
and retained in an image-scoped local cache. Docker must be available for first
use of an uncached resource. Existing active contracts are not silently replaced
by a new bootstrap; use the explicit update/recovery lifecycle.

The bundled bootstrap contract supports first startup. At startup the GUI checks
[the official contract source](https://raw.githubusercontent.com/MirkoZETA/monet-rcsa-exercise-tool/master/backend_contract.json)
asynchronously. The notice identifies whether the update changes the contract
alone, the Docker image reference, or the backend version. **View Details**
shows the current and available versions, images and contract revisions.
Choose **Continue with Current Contract** to keep using it, or **Update** to
apply the available contract. Update prepares the required pinned Docker image,
retains the previous contract for rollback and restarts the GUI. Unavailable
or invalid remote data leaves the local contract usable. Internet is not required
on every startup when the local contract, image and needed resources already exist.
Compatible contract updates can configure supported backend changes; arbitrary
new semantics may still require GUI changes. See the
[contract maintenance guide](docs/contract-maintenance.md).

## Licensing

Original GUI contributions are licensed under GPL-3.0-only.
The [licensing scope](LICENSING.md) includes the root
contract/schema contributions. The existing backend remains
MIT-licensed.
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) documents third-party
dependencies and topology resource rights. For a binary installation, use the
notices and matching source materials supplied with that release.
