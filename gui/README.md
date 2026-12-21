# MONet GUI

Use MONet v0.2.1 to explore how optical networks route traffic and allocate
spectrum. Students can run simulations and compare results. Instructors can
follow the same steps to prepare a classroom exercise.

## What you need

| MONet GUI package target | File ending |
| --- | --- |
| Windows 11 or Windows 10 version 1809 or later, x64 | `windows-x86_64-Setup.exe` |
| Mac with an Apple chip | `macos-arm64.zip` |
| Mac with an Intel chip | `macos-x86_64.zip` |
| Ubuntu 24.04, x64 | `linux-x86_64.tar.gz` |

Docker runs the simulator in the background. Install it separately and have
internet access for the first download of the simulator. The app saves results
in your Documents folder, so make sure you can write files there. The desktop
packages include Python. Docker has its own system requirements. For a managed
classroom computer, ask your instructor or IT team to set up Docker and the app.

## Quick Start

1. **Start Docker.** Install and open Docker Desktop on
   [Windows](https://docs.docker.com/desktop/setup/install/windows-install/) or
   [Mac](https://docs.docker.com/desktop/setup/install/mac-install/). Wait for it
   to start. On Windows, if the Docker menu offers **Switch to Linux
   containers**, choose it. On Ubuntu, use a computer where
   [Docker Engine](https://docs.docker.com/engine/install/ubuntu/) is running
   and available to your account. Ask your instructor or IT team for help with
   Linux setup if needed.
2. **Download and open MONet.** Choose the file for your computer under
   **Assets** on the [MONet GUI v0.2.1 release page](https://github.com/MirkoZETA/monet-rcsa-exercise-tool/releases/tag/gui-v0.2.1).
   - **Windows** — Run the Setup file. If it offers to install the Microsoft
     prerequisite, follow the prompts. Open **MONet** from the Start menu.
   - **Mac** — If unsure which package to choose, look for the chip or
     processor under **Apple menu → About This Mac**. Extract the ZIP and
     open **MONet-GUI.app**. Keep the app bundle intact.
   - **Ubuntu** — Extract the archive and open **MONet-GUI-Linux**. Keep it in
     the extracted folder with its `_internal` folder.
3. **Wait for the startup checks.** The app downloads the simulator if needed.
   If offered a simulator configuration update, you can choose
   **Continue with Current Contract** for this walkthrough. See
   [Troubleshooting](#troubleshooting) if the main window does not open.
4. **Run your first simulation.** Click **+ New Simulation**. Keep the preset
   values for a first run, or use the settings from your exercise. Click
   **Run Simulation**. The run appears in **Active Simulations**. On a
   compact screen, click the **Active Simulations** header if it is collapsed.
5. **See the result.** Wait for the run to show **Completed** in **Active
   Simulations**. Make sure its **View** box is checked. In **Network**,
   choose **Single Run** and select that run. Hover over the map or click a
   node or link to see details.

If the interface is too small, open **More actions (⋯) → Interface Size**
and select 125%, 150%, 175%, 200%, 300% or 400% of your system's usual interface size.
Close and reopen MONet to apply the choice. Select **System Default** and
reopen MONet to return to the system's scaling.
If the enlarged interface leaves too little room for the workspace controls
on the primary screen, MONet resets this preference to **System Default** and
reopens automatically. Your operating system's display scaling is preserved.

## Explore and compare results

- **Network** lets you browse a **Topology**, inspect a **Single Run**,
  **Compare** a baseline with a compatible run on the same topology, or use
  **Multi-Run** to inspect visible runs on the selected topology. The map
  legend explains colors and markers. Use **Fit Network** to reset the map
  view and keep the nodes and directional arrows clear of the overlays when
  space permits.
- **Inspector** gives a quick summary when you select a node or link.
  Choose **Open Full Inspector** for topology properties or the report
  table. Hover over metric names and summaries for explanations.
- **New Plot** beside the visualization tabs opens the Gallery, with plots
  for utilization, demand, lightpaths and signal quality. The action shows
  a plus icon when the tab strip is crowded. Hover over the data or open
  **Plot Info** for units, what was counted and why data may be missing.
  Use **Style** to adjust the colors, grid and legend.
  Custom Plot legends may show numbered series in a compact workspace.
  Open **Plot Info** for their full simulation names and appearance.
- **Export** saves the active scientific plot as SVG, PDF or PNG with its
  current appearance. Choose a filename, folder and figure size.

### Export the Network

Open **Network**, choose a topology or show a result, and select **Export**.

- **Full Network** fits the entire topology to the chosen size and keeps the
  current mode, metric, colors and label setting. It saves SVG or PDF for
  vector output, or PNG at your selected resolution. **Include Legend** adds
  the scale and run information beside the map. If a long legend needs more
  room, choose a larger Network Size.
- **Current View** saves a PNG at the viewport's pixel dimensions. Pan or zoom
  to frame the area, select a node or link for the Quick Inspector, and
  expand the legend if you want its details in the image. Visible overlays
  and selection highlighting appear as shown. The toolbar and the **Active
  Simulations** dock stay outside the image.

Enter a filename and choose a writable destination folder. If a file already
has that name, the app adds a numeric suffix.

### Build a custom plot

Open **New Plot → Custom Plots → Create Custom Plot**. Choose a CSV report
from the visible, validated simulations. Nested reports appear by their
relative paths. **Preview Rows…** shows up to eight source rows from a
selected simulation. Choose the exact CSV headers for the chart you want,
enter a name, and choose **Save and Open**. You can also type a report-relative
path and exact header names before loading simulations.

- **Scatter** uses paired numeric values from each row. **Line** connects
  them in the chosen order, including repeated X values. For both, you can
  keep each pair or group by X to count rows, average Y, or sum Y.
- **Bar** shows categories separately for each simulation. **None** draws
  one bar per usable row. **Count**, **Mean**, and **Sum** group rows by
  the exact X value. **Histogram** counts rows in shared bins, with
  equal-width bins on the selected X scale. **Box Plot** shows a separate
  distribution for each simulation.
- Choose **All**, **Latest per run**, or **Specific period** when the CSV
  contains `report_period`. **All** includes every period and record type.
  Latest periods can differ between simulations. **Plot Info** shows which
  records contributed, which rows were excluded, and why a run is missing.
- For numeric axes, choose **Linear** or **Logarithmic**. Log axes require
  positive plotted values. Titles and axis labels are optional. CSV
  sources and choices determine the meaning of the plots. You are responsible
  for interpreting them.

Open a saved card to reopen its plot. Use the card’s **⋯** menu to edit or
delete it. Closing a tab keeps its definition. Deleting the definition leaves
the underlying reports and exported files in place. Select any category
heading to expand or collapse it.

## Keep, reopen or stop a simulation

Completed runs are saved automatically in `MONet GUI/results` inside your
Documents folder. Choose **Add Existing Run** in **Active Simulations** or
**More actions (⋯)**. The newest runs appear first. Search by name, Run ID
or parameter, or filter by network. Select a row to read its recorded
parameters in **Run details**. Use Ctrl or Shift to select more than one
run (Command or Shift on Mac). Filtering clears the selection of any row
that disappears. Check the selected count before choosing **Add Selected**.

When moving a run, keep its entire folder together. **Remove Selected**
takes it out of the list and keeps its files on disk.
To see the reports and logs, right-click a simulation row (or focus it and
press Shift+F10) and choose **Open Simulation Folder**. The action is
available when the run's folder exists.

Double-click **Display Name** in **Active Simulations** to rename a run.
Completed runs keep their names. If a name is already in use when you
reopen a run, you can choose a temporary name for this session. Colors
and **View** selections also apply to the current session.

To stop a queued or running simulation, select it, click **Cancel Selected**
and confirm. Wait for cancellation to finish before closing the app. A forced
exit can leave the simulation running in Docker. If cancellation ends with
**Failed**, open **More actions (⋯) → Simulation Diagnostics** to see what
happened. Select a simulation to see its current phase, elapsed time and
recent output. Execution time starts when the job leaves the queue and
includes preparation and finalization. Partial reports and logs are kept
for troubleshooting.

### When View is unavailable

Double-click the status for details. Wait while a run shows **Validating**.
**Invalid Data** means the app found a problem in the reports.
**Validation Deferred** means a required resource may be missing or the app
could not confirm compatibility. If the app is still preparing the network
map, validation resumes when it's ready. If you change or repair the run's
files, remove the row and add the run again before viewing or exporting.
You can reopen older runs whose reports and network map are compatible.

## Troubleshooting

| Problem | What to do |
| --- | --- |
| Docker or simulator startup fails | Check that Docker is running, that Windows is using Linux containers, or that your account can access Docker on Linux. Check internet access for the simulator download. Choose **View Error** for details, then **Retry**. |
| A simulation fails | Open **More actions (⋯) → Simulation Diagnostics** and check the logs. Viewing and plotting require a completed, validated result. |
| A map or plot resource is unavailable | Make sure Docker is running, then choose **More actions (⋯) → Retry Plot Resources**. |
| An export fails | Choose a writable folder outside the app, source checkout or Python environment. If the run's files changed, remove and re-add the run, then reopen **Export**. |
| The results folder is unavailable | Check that your Documents folder is writable. On managed computers it may be redirected. |
| Startup reports an invalid stored configuration | Use the recovery or rollback option shown at startup. Keep your configuration and results files. Reinstalling the app keeps the active simulator configuration. |

### Installation details

- **Windows.** The unsigned installer may trigger SmartScreen. Windows 10
  version 1809 or later is the intended minimum. Prior desktop verification
  was on Windows 11. If the app can't find Docker after installation, try
  restarting Windows Explorer. Setup can download the Microsoft Visual C++
  Redistributable x64 (14.52.37025.0 or later) if needed. Follow Microsoft's
  prompts. If asked to restart, run MONet Setup again after the restart.
  For offline setup, install the prerequisite first. Use Windows Settings
  to uninstall the app. Your settings, simulations and exports are kept.
  [Microsoft x64 Redistributable](https://aka.ms/vc14/vc_redist.x64.exe)
- **Mac.** Packages are ad-hoc signed. Gatekeeper can restrict these
  unnotarized apps. Older macOS versions and interactive use with Docker
  Desktop have limited verification.
- **Linux.** Compatibility outside Ubuntu 24.04 depends on the system
  libraries. If a launch from the VS Code Snap fails with
  `xsettings` and `antialiasing`, try opening the app from a regular
  desktop session. The [Linux source and launch notes](packaging/README.md#run-from-source)
  describe the theme workaround.

### Simulator updates and offline use

MONet v0.2.1 starts with the bundled v0.3.1 simulator contract on a fresh
installation. Existing installations use their saved active contract.
Compatible simulator updates can use the same GUI. Changes to the simulator
interface or the meaning of its results may require a GUI update.

If startup offers an update, choose **View Details** to see what changes.
**Continue with Current Contract** keeps your current simulator setup.
**Update** prepares the simulator, keeps the previous configuration for
rollback and restarts the app. You can work offline once the configuration,
simulator and any maps you need are available locally.

## Technical and licensing documents

- [Run from source or build desktop packages](packaging/README.md) for
  developers and packagers.
- [Maintain the simulator contract](docs/contract-maintenance.md) when
  integrating a backend release or updating its report mappings.
- [GUI licensing](LICENSING.md) and [third-party notices](THIRD_PARTY_NOTICES.md)
  cover the GPL-3.0-only GUI, the separate MIT-licensed backend and third-party
  components. Use the notices and matching source materials supplied with your
  binary release.
- [Find corresponding source, rebuild or replace libraries](packaging/rebuild-and-replace.md)
  for recipients and distributors of the desktop packages.
