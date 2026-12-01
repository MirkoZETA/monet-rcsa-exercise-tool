# Native GUI builds and qualification

These recipes build GUI 0.1.0 with the production backend v0.3.0 contract/schema,
contract-defined Docker topology resources (not bundled data), PyQt6 and Matplotlib's QtAgg/Agg/SVG/PDF backends. Docker is
needed for simulations, not for building. Use a reviewed complete checkout with
root contract files; run the commands below from its root. This guide describes
existing build tools, not an announcement of public packages.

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
No source checkout tests are build inputs. Do not cross-build Windows/macOS here.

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
The spec derives bundle version from `gui/pyproject.toml`; confirm `0.1.0` in new
artifacts. These are development signatures, not Developer ID/notarization or a
Gatekeeper-acceptance guarantee. Finder Docker PATH, older macOS versions and
interactive Docker Desktop behavior still require separate qualification.

## Existing manual native workflow

The repository's `gui-native-build-smoke.yml` workflow is manual-only and
read-only; it prepares Windows x86_64, Ubuntu 24.04 x86_64 and both native
macOS architectures. Each uses Python 3.12 and architecture-specific hash locks. An owner
may dispatch it from Actions after reviewing the branch and making the workflow
available on the default branch. It uploads application archives and manifests;
it does not publish a release or backend image. New workflow execution requires
owner commit/push and manual dispatch; unexecuted jobs remain NOT RUN.

The collector checks contract/schema hashes and absence of bundled topology data, Qt/Matplotlib resources and
macOS architecture/development signature. Its manifest records source commit,
platform, Python/dependencies, backend/image and archive SHA-256, with separate
build, frozen-startup, Docker and end-to-end statuses. Versioned archives use `MONet-GUI-0.1.0-<platform>-<arch>`: Windows/macOS `.zip`,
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

## User smoke checklist and diagnostics

- Start Docker Desktop with Linux containers or an accessible Linux engine.
  Check `docker --version` and `docker info`; startup must explain missing engine,
  image or permissions and offer Retry after the problem is corrected.
- Launch the complete bundle from a different working directory. Submit a short
  default simulation; inspect Queued/Running/Completed and its enabled View box.
  Results are saved automatically under Documents → `MONet GUI/results`.
- Reload via Add Existing Run, inspect Network modes and a selected node/link,
  open Gallery plots and test hover/Details plus hide/show/name/color changes.
- Export SVG/PDF/PNG to a writable folder; test an invalid folder and an existing
  filename. Existing exports and the live plot must survive failures.
- Close cleanly, reopen and reload results. Test paths with spaces/Unicode, startup
  recovery/restart with disposable configuration, and engine stop/retry only when
  no other work depends on Docker. Do not delete existing user data.

For failures retain OS/Python/Docker versions, manifest/build-info, exact action
and relevant simulation logs from More actions → Simulation Diagnostics.
Inspect a console build for Qt plugin errors. Do not post personal result data or
credentials with diagnostics. Windows manual smoke is separate from automated
CI; native macOS Docker Desktop qualification is not required before the initial
educational release. CI probes do not claim either one passed.

Contract seed, active-copy storage and explicit update/recovery behavior are
explained in [contract maintenance](../docs/contract-maintenance.md).
See the [GUI quickstart](../README.md) for usage. Before distributing a native package, review GUI licensing, resource rights,
applicable third-party notices, corresponding-source obligations and user
replacement/relink rights. Notice collection is an inventory aid, not a
compliance determination.

Topology resources are loaded from the installed digest-pinned backend image and
cached per image. Native bundles contain the bootstrap contract/schema, never
backend topology JSONs or a fallback manifest. A cold cache requires Docker.

## Release evidence and source delivery

The GUI workflow keeps `upload_artifacts=false` by default. In that mode the
collector runs with `--reports-only` and uploads only the dedicated `reports/`
directory: build metadata, legal inventory/texts, checksums and unresolved gaps.
No executable archive is created/uploaded. The existing explicit opt-in remains
available only for the later owner-approved package-distribution step.

Use [source/replacement instructions](rebuild-and-replace.md), the checksum-pinned
[source index](source-index.json), and [release checklist](release-checklist.md).
These reporting changes need a new native run after owner integration. Current
passing CI logs establish installed versions; they cannot replace absent native
inventories or prove corresponding-source/replacement compliance.

For final application source, run this only in the integrated **public** repository
at the exact commit used by the final binary jobs (never archive the private tree):

```sh
git archive --format=tar.gz --prefix=MONet-GUI-0.1.0/ RELEASE_COMMIT \
  gui backend_contract.json backend_contract.schema.json \
  .github/workflows/gui-native-build-smoke.yml > MONet-GUI-0.1.0-source.tar.gz
sha256sum MONet-GUI-0.1.0-source.tar.gz
```

First confirm the public `gui/` tree contains no private tests, fixtures, caches or
`docs/binary-distribution.md`. Update the **external release-delivery index** with
the final commit/archive hash and verified native report hashes; the checked-in
source catalog retains the prepared a649ae51 baseline as historical evidence.
Keep the final sources, patches, build configuration and notices available with
the binaries beyond the short Actions artifact retention period.
