# Build MONet GUI for desktop

These recipes build GUI 0.1.1 with the bootstrap contract and schema for
backend v0.3.0, PyQt6 and Matplotlib's QtAgg, Agg, SVG and PDF backends. Use a
complete source tree with the root contract files and run the commands from its
root. Docker is required to run simulations and retrieve uncached topology data.

## Windows x86_64

Use Windows with Python 3.12 x64 and Git. In PowerShell:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\gui\packaging\build_windows.ps1
# Explicit interpreter if Python Launcher is unavailable:
.\gui\packaging\build_windows.ps1 -PythonExe 'C:\Python312\python.exe'
```

ExecutionPolicy applies to that process only. The script creates/reuses
`.venv-windows-build`, installs the hash-locked Windows requirements, verifies the
environment and runs PyInstaller. First build needs access to PyPI. Output is
`dist\MONet-GUI\MONet-GUI.exe`: keep the entire folder and `_internal` together.
`build-info.json` records commit/branch, dirty files and dependency versions.

`-Clean` rebuilds the recipe's environment and selected output/intermediate
folders; it does not delete simulation results. `-Console` builds a separate
`MONet-GUI-Console` diagnostic variant. Build errors return nonzero; retain the
build transcript/environment record and PyInstaller warning file for diagnosis.
Linux/macOS cannot build this Windows executable through this recipe.

## Linux x86_64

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

## macOS arm64 and Intel x86_64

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
The spec derives the bundle version from `gui/pyproject.toml`. Confirm `0.1.1` in
the bundle's Info.plist. The build uses ad-hoc signing. Gatekeeper can restrict
unnotarized apps. Check Docker CLI discovery from Finder and verify interactive
Docker Desktop use on the intended macOS version.

## Native workflow and artifacts

The manually dispatched `gui-native-build-smoke.yml` workflow builds on
Windows x86_64, Ubuntu 24.04 x86_64, and both native macOS architectures.
Each job uses Python 3.12 and an architecture-specific hash lock. The workflow
uses read-only repository permissions.

- With the default `upload_artifacts=false`, the collector runs with
  `--reports-only`. Successful jobs upload the `reports/` directory, which
  includes build metadata, the legal inventory and texts, checksums, and gaps.
- With `upload_artifacts=true`, successful jobs also upload the complete
  package, manifest and SHA-256 file as workflow artifacts.

The collector checks contract/schema hashes and absence of bundled topology data, Qt/Matplotlib resources and
macOS architecture/development signature. Its manifest records source commit,
platform, Python/dependencies, backend/image and archive SHA-256, with separate
build, frozen-startup, Docker and end-to-end statuses. The collector reads the
GUI version from `gui/pyproject.toml`. Archives use
`MONet-GUI-0.1.1-<platform>-<arch>`: Windows/macOS `.zip`,
Linux `.tar.gz`, plus `<archive>.manifest.json` and `<archive>.sha256`. Each
contains the shared `legal/` notice inventory and retained original texts.
The collector checks their hashes but does not approve redistribution.

CI's opt-in `--probe` launches the actual executable offscreen from an isolated
working directory for 20 seconds, deliberately without Docker on PATH. A fresh
active contract plus a surviving process establishes bounded startup/import/basic
Qt initialization, not interactive MainWindow or simulation success. The probe
is restricted to disposable GitHub runners. Windows uses temporary LOCALAPPDATA;
macOS uses the fresh runner account's otherwise absent Application Support
record and refuses an existing active record. No HOME override is used. Local
collection does not probe by default, and local `--probe` is refused.

## Verify a native build

- Start Docker Desktop with Linux containers or an accessible Linux engine.
  Check `docker --version` and `docker info`; startup must explain missing engine,
  image or permissions and offer Retry after the problem is corrected.
- Launch the complete bundle from a different working directory. Submit a short
  default simulation and check that **View** enables after validation. Cancel a
  separate running job and confirm it stops. Results are saved automatically
  under Documents → `MONet GUI/results`.
- Rename a completed run, reopen the app and check its saved name via **Add
  Existing Run**. Inspect a node/link and switch **Color Palette** in Single Run
  and Multi-Run. Check **Appearance** and hover/**Details** on a Gallery plot.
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
