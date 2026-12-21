# Run from source or build MONet GUI for desktop

This guide is for developers running the GUI from source and maintainers
building or checking desktop packages. To install a released app for class,
start with the [MONet GUI Quick Start](../README.md#quick-start).

## Run from source

Use Python 3.12 or 3.13 in an isolated virtual environment and a complete
source tree with the root contract and schema. From the repository root with
the environment active, run:

```sh
python -m pip install -e ./gui
python -m monet_gui
```

The supported source layout uses the root contract and schema alongside
`gui/`. The standalone wheel lacks those files. Running the desktop app
from source still requires Docker for simulations and uncached topology.

On Linux Wayland, a launch from the VS Code Snap can inherit incompatible
GNOME schemas and fail with `xsettings` and `antialiasing`. The app
defaults to the generic Qt platform theme in that environment and respects
an explicit `QT_QPA_PLATFORMTHEME` setting. For older builds or other
launchers, start from a regular desktop terminal or prefix the launch
command with `QT_QPA_PLATFORMTHEME=generic`, for example
`QT_QPA_PLATFORMTHEME=generic python -m monet_gui` or
`QT_QPA_PLATFORMTHEME=generic ./MONet-GUI-Linux`.

## Build desktop packages

These recipes build GUI v0.2.1 with the v0.3.1 bootstrap contract, its schema,
PyQt6 and Matplotlib. Use a complete source tree and run the commands from its
root. Docker is required to run simulations and retrieve uncached topology data.

### Windows x86_64

Build on Windows with Python 3.12 x64, Git and PowerShell. The package targets
Windows 10 version 1809 or later and Windows 11 on x86_64. The build host
needs the external x64 Visual C++ Redistributable to run the application.

```powershell
.\gui\packaging\build_windows.ps1
.\gui\packaging\build_windows_installer.ps1 -Output "$env:TEMP\monet-artifact" -IncludePackage
```

The first command creates or reuses `.venv-windows-build`, installs the
hash-locked Windows requirements, verifies the environment and builds the
internal PyInstaller bundle at `dist\MONet-GUI`. The second obtains and
verifies the pinned Inno Setup compiler and creates the single
`MONet-GUI-0.2.1-windows-x86_64-Setup.exe`. Keep the onedir bundle for
inspection and retain the reported compiler, installer recipe, notice and
binary SHA-256 values with the build revision. The installer uses Inno Setup
6.7.4 and RemObjects Pascal Script. The installed `windows-installer-notices.txt`
records their notices. [Inno Setup source](https://github.com/jrsoftware/issrc/tree/is-6_7_4)
[RemObjects Pascal Script](https://www.remobjects.com/ps/)

Setup installs per user under `%LOCALAPPDATA%\Programs\MONet GUI`. It
checks for Microsoft Visual C++ Redistributable x64 version 14.52.37025.0
or later. When missing, Setup asks before downloading the Microsoft installer
over HTTPS. Windows verifies the signature, publisher, installer identity
and minimum version before interactive Microsoft setup starts. For unattended
installation, install the prerequisite first.
[Microsoft download for manual installation](https://aka.ms/vc14/vc_redist.x64.exe)

The Setup and application executables use `monet.ico`, derived from the
application's editable `gui/src/monet_gui/ui/monet-mark.svg`. Installed
shortcuts and the uninstall display use MONet. The installer identity and
existing installation directory support upgrading earlier releases.

The installed `MONet-GUI.exe` starts directly from its shortcuts. For library
replacement, copy the installed application directory or replace the
compatible shared libraries in place with MONet GUI closed.
[Rebuild and replacement guide](rebuild-and-replace.md)

The Windows build uses the hash-locked NumPy wheel and pinned delvewheel as
a build tool. It rewrites the two affected NumPy extension imports in
disposable build copies to use the standard `msvcp140.dll` name, updates their
wheel RECORD entries and removes the app-local runtime files from collection.
Keep the original NumPy notices. Preserve the recipes and tool and wheel
identities with corresponding source to reproduce the modified extensions.
`build-info.json` and the native report record original and modified hashes,
the exact transformation and the external runtime prerequisite.

`-Clean` rebuilds the recipe's environment and selected output/intermediate
folders; it does not delete simulation results. `-Console` builds a separate
`MONet-GUI-Console` diagnostic variant. Build errors return nonzero; retain the
build transcript/environment record and PyInstaller warning file for diagnosis.
Linux/macOS cannot build this Windows executable through this recipe.

### Linux x86_64

Use native Linux x86_64 and Python 3.12. The release workflow selects Ubuntu 24.04;
this sets a host ABI/Qt baseline, not a guarantee for every Linux distribution.

```bash
python3.12 gui/packaging/build_linux.py --output /tmp/monet-linux
/tmp/monet-linux/venv/bin/python gui/packaging/collect_native_artifact.py \
  --bundle /tmp/monet-linux/dist/MONet-GUI-Linux \
  --output /tmp/monet-linux-artifact --arch x86_64
```

The builder uses `requirements-linux-x86_64.lock`, binary-only hash-verified wheels
and exact environment-version checks. Output is a complete native onedir tree;
its `.tar.gz` archive preserves links and permissions. The spec retains the
interpreter's expat library when present to avoid the observed Conda ABI mismatch.
Build each target on its native platform.

### macOS arm64 and Intel x86_64

Build on a matching native Mac with Python 3.12; cross-architecture/OS builds are
refused. For Apple Silicon:

```bash
python3.12 gui/packaging/build_macos.py --arch arm64 --output /tmp/monet-arm64
/tmp/monet-arm64/venv/bin/python gui/packaging/collect_native_artifact.py \
  --bundle /tmp/monet-arm64/dist/MONet-GUI.app \
  --output /tmp/monet-arm64-artifact --arch arm64
```

Intel uses `--arch x86_64` and a separate output directory. Each architecture uses
its own existing wheel/hash lock, including build-only macholib. Keep the complete
`.app`; the collector's native `ditto` archive preserves links and permissions.
The spec derives the bundle version from `gui/pyproject.toml`. Confirm `0.2.1` in
the bundle's Info.plist, with the MONet display name and `monet.icns` icon
derived from the same SVG mark. The build uses ad-hoc signing. Gatekeeper can restrict
unnotarized apps. Check Docker CLI discovery from Finder and verify interactive
Docker Desktop use on the intended macOS version.

## Native workflow and artifacts

The manually dispatched `gui-native-build-smoke.yml` workflow builds on
Windows x86_64, Ubuntu 24.04 x86_64, and both native macOS architectures.
Each job uses Python 3.12 and an architecture-specific hash lock. The workflow
uses read-only repository permissions.

- With the default `upload_artifacts=false`, successful jobs upload the
  `reports/` directory, which
  includes build metadata, the legal inventory and texts, checksums, and gaps.
  The Windows job still compiles and tests the installer.
- With `upload_artifacts=true`, successful jobs also upload the complete
  package, manifest and SHA-256 file as workflow artifacts. The Windows job
  also produces a separate onedir artifact for inspecting the installed payload.

The collector checks contract/schema, project metadata and logo hashes, absence of bundled topology data, Qt/Matplotlib resources and
macOS architecture/development signature. Its manifest records source commit,
platform, Python/dependencies, backend/image and archive SHA-256, with separate
build, frozen-startup, Docker and end-to-end statuses. The collector reads the
GUI version from `gui/pyproject.toml`. Packages use
`MONet-GUI-0.2.1-<platform>-<arch>` with `-Setup.exe` on Windows, `.zip`
on macOS and `.tar.gz` on Linux. Each package includes the `legal/` notice
inventory and retained original texts and has a companion manifest and
SHA-256 record. The notice inventory describes the collected components and
available texts. Consult the release-specific source and replacement materials
for the applicable distribution requirements. The separate `release-gaps.json`
report records unresolved source, notice and replacement checks for distributors.

CI's opt-in `--probe` launches the actual executable offscreen from an isolated
working directory for 20 seconds, deliberately without Docker on PATH. A fresh
active contract plus a surviving process establishes bounded startup/import/basic
Qt initialization, not interactive MainWindow or simulation success. The probe
is restricted to disposable GitHub runners. Windows uses temporary LOCALAPPDATA;
macOS uses the fresh runner account's otherwise absent Application Support
record and refuses an existing active record. The Windows job tests install,
payload hashes, shortcuts, direct startup, reinstall and uninstall with the
runner runtime already present. Interactive prerequisite setup needs a
desktop test. Local collection runs without the CI probe.

## Verify a native build

- Start Docker Desktop with Linux containers or an accessible Linux engine.
  Check `docker --version` and `docker info`; startup must explain missing engine,
  image or permissions and offer Retry after the problem is corrected.
- Launch the complete bundle from a different working directory. On Windows,
  use the installer and check its missing, older and sufficient x64 runtime
  paths in disposable environments. Test the refreshed package on an actual
  Windows 10 desktop separately from Windows Server CI. Submit a short
  default simulation and check that **View** enables after validation. Cancel a
  separate running job and confirm it stops. Results are saved automatically
  under Documents → `MONet GUI/results`.
- Rename a completed run, reopen the app and check its saved name via **Add
  Existing Run**. Inspect a node/link and switch **Color Palette** in Single Run
  and Multi-Run. Open a plot from the Gallery and check **Style**, **Plot Info**,
  and the plot's hover information.
- Export SVG/PDF/PNG to a writable folder; test an invalid folder and an existing
  filename. Existing exports and the live plot must survive failures.
- Close cleanly, reopen and reload results. Test paths with spaces/Unicode, startup
  recovery/restart with disposable configuration, and engine stop/retry only when
  no other work depends on Docker. Do not delete existing user data.

For failures retain OS/Python/Docker versions, manifest/build-info, exact action
and relevant simulation logs from More actions → Simulation Diagnostics.
Inspect a console build for Qt plugin errors. Do not post personal result data or
credentials with diagnostics. Record Windows manual smoke and interactive macOS
Docker Desktop checks separately from the automated startup probe.

Contract seed, active-copy storage and explicit update/recovery behavior are
explained in [contract maintenance](../docs/contract-maintenance.md).
See the [GUI quickstart](../README.md) for usage. Native bundles contain the
bootstrap contract and schema. Topology resources come from the digest-pinned
backend image and are cached locally.

## Release evidence and source delivery

Review the [release checklist](release-checklist.md) and
[source and replacement instructions](rebuild-and-replace.md).
Use the source index and SHA-256 checksums supplied with the binaries for
the release you are verifying. A tree with subsequent edits can differ from
the source used to build those binaries.

When building packages for distribution, archive the matching application
sources, contract and schema, build configuration, scripts and applicable
notices from the actual build revision. Record the source revision and archive
hashes alongside the binary and report hashes. Keep corresponding sources,
patches, build instructions and notices available with the binaries beyond the
workflow artifact retention period.
