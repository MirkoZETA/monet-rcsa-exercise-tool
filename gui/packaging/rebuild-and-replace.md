# Source delivery and library replacement — MONet GUI 0.1.0

These instructions accompany source preparation, not a declaration of approved
binary redistribution. Keep original GPL/LGPL and third-party texts. Users may
modify/rebuild compatible libraries and run the resulting application; do not
require the owner's signing key or prohibit permitted reverse engineering.

## Exact source delivery

The checked [source index](source-index.json) identifies the successful native run
46710888963 and application commit `a649ae51db9d72f2380c7428a73456d86e60dfb2`.
The prepared source directory contains the actual 87-file GUI source archive,
upstream source archives and SHA256SUMS, not just download links. It excludes
backend topology datasets and private tests/reports. Archive checksums were
computed and checked against publisher digests where recorded. Versions in locks
are installed build-environment versions; only legal inventories establish which
components were actually shipped. Supplemental source archives are not a claim
that every installed build tool is redistributed or has a source obligation.

PyQt6 is 6.12.0, its Qt runtime wheel is 6.12.1, and PyQt6-sip is 13.13.1.
Do not confuse the compile-time QT_VERSION_STR with runtime qVersion(). The logs
identify CPython 3.12.16 on Linux and 3.12.10 on Windows/both Macs. The source index
also retains interpreter source and supporting PyQt build-tool sources.

The upstream Qt archive is **not proof** of complete source equivalence to the
Riverbank wheel: obtain its exact patches, configuration, compiler/SDK versions,
and bundled/system third-party provenance. The PyQt sdist requires SIP >=6.17,<7
and PyQt-builder >=1.20,<2; pinned supporting archives in the index are source
rebuild inputs, not evidence of which tools built Riverbank's wheels.

For each final binary, bind the release to its exact public commit, archive hash,
report hashes, four lock hashes, Python version and build metadata. Supply the
matching application source and changed build/install instructions too. Any later
release-preparation commit requires a regenerated application archive/index; the
current application archive describes the earlier passing run, not uncommitted
changes. Ship exact source archives/index beside binaries through durable,
equivalent download access; expiring Actions artifacts are review evidence, not
the sole long-term source-delivery location. A generic latest-version link or a
promise to provide source later does not complete this delivery plan.

Verify the prepared directory on Linux/macOS with `sha256sum -c SHA256SUMS`
(or `shasum -a 256 -c SHA256SUMS` on macOS). On PowerShell, compare
`(Get-FileHash -Algorithm SHA256 <file>).Hash.ToLowerInvariant()` with the index.
Keep archives and any vendor patches unchanged with the release.

## Obtain the native evidence first

Run the manual GUI workflow with `upload_artifacts=false`. All four native jobs
inspect/probe their bundles and upload **reports only**: legal-inventory.json,
build-metadata.json, release-gaps.json, retained legal texts and report-sha256.json.
The existing executable-upload opt-in remains disabled by default; leave it false
during evidence collection. No application archive is created with --reports-only.
Only an explicit later upload_artifacts=true run archives/uploads application
packages; do not enable it until the release gates below are complete.
Review each platform independently. A passing build is not source/replacement proof.

For every selected GPL/LGPL component, match exact name/version/native-file hashes
to source plus patches and configuration. Review unknown native owners, empty
notices and missing versions from release-gaps.json. Linux inventories now record
Debian source-package names/versions: retrieve the exact `.dsc`, original source
and Debian/Ubuntu patch tarballs using `apt-get source PACKAGE=SOURCE_VERSION`
with matching source repositories enabled; retain their checksums and packaging
recipes. Do not substitute current upstream source for distro-patched binaries.
Qt's bundled codecs, OpenSSL, NumPy's BLAS/Fortran runtimes, Pillow codecs, Python
and native plugins need their own applicable notices/terms; the license expression
of a parent Python package does not establish terms for every embedded library.
Apply exact license exceptions where present; do not blanket-classify all native
code as GPL. Wheel-vendor configurations are still missing until obtained.

## Rebuild a compatible shared Qt and PyQt

Use a disposable build area, the matching native architecture, and the compiler,
SDK/deployment target and module/features determined from the actual vendor build.
Windows requires a suitable MSVC developer shell; Linux requires the applicable
compiler/development libraries; Macs require matching Xcode/SDK. CMake and Ninja
are Qt build tools, not new MONet runtime dependencies.

A baseline shadow-build command sequence is below. It is **not a recovered wheel
recipe**: retain vendor patches and add the verified architecture, ABI, modules,
features and third-party linkage options before treating it as reproducible.

```sh
mkdir qt-build
cd qt-build
/path/qt-everywhere-src-6.12.1/configure -prefix /absolute/qt-prefix \
  -opensource -confirm-license -release -shared -nomake tests -nomake examples
cmake --build . --parallel
cmake --install .
```

On Windows use `configure.bat` from the developer shell and a native Windows
prefix. On Mac retain the architecture and deployment target of the app. Build
all modules/plugins used by its inventory; do not silently omit a platform plugin
or linked module to make a smaller build. Save configure summaries, CMakeCache,
compiler/SDK versions and all patches alongside the source index.

Create a matching CPython virtual environment. Install the indexed SIP and
PyQt-builder supporting source versions plus their declared build dependencies
in that environment, then build the indexed PyQt6-sip sdist. From the extracted
PyQt6-6.12.0 directory run the source's `sip-install` with the newly built Qt:

```sh
sip-install --confirm-license --qmake /absolute/qt-prefix/bin/qmake --verbose
python -c "from PyQt6.QtCore import QT_VERSION_STR, qVersion; print(QT_VERSION_STR, qVersion())"
```

Use native path syntax on Windows. Do not reinstall the PyQt6-Qt6 wheel over the
custom Qt. Record exact generator/tool versions and build logs. Rebuild the GUI
with the supplied platform spec and a controlled environment containing these
bindings/Qt; the normal build wrappers install stock wheels from locks, so rerunning
them is a stock reproduction, not a custom-library replacement exercise.
Rebuilding with changed compatible libraries requires documenting that intentional
deviation from stock locks; do not falsely reuse the old artifact's hashes.

## Replace libraries in an existing bundle copy

1. Copy the complete onedir folder or `.app`; retain the original. Read that
   artifact's legal-inventory.json/native_libraries and build metadata. Locate its
   QtCore, QtGui, QtWidgets and every dependent Qt library/plugin using their actual
   relative paths; aliases/symlinks are significant. Do not guess paths from a
   different platform's wheel. Current final per-platform path tables remain
   UNVERIFIED until report-only CI outputs are available.
2. Replace the compatible library and its required dependent libraries/plugins
   in the **copy**, retaining filenames, architecture, ABI, release/debug mode,
   install names and directory/symlink layout. Windows/Linux typically collect
   under `_internal`; Mac frameworks/resources have bundle links. Never mix arm64
   and x86_64 or copy an incomplete Qt installation into an unrelated directory.
3. Inspect linkage: `ldd`/`readelf -d` on Linux, `otool -L` and `lipo -archs` on
   Mac, or MSVC `dumpbin /DEPENDENTS` on Windows. Preserve compatible loader paths;
   if changed Mac paths require `install_name_tool`, record every adjustment.
   Replacing a Qt DLL alone does not establish all dependent plugin compatibility.
4. On Mac, work on the copy, sign changed inner frameworks/libraries and finally
   the app with a local ad-hoc identity (`codesign --force --sign - <path>`), inner
   components first. Then verify `codesign --verify --deep --strict <copy.app>`.
   Preserve required entitlements and links. No owner signing key is needed.
   Ad-hoc signing is not notarization; record Gatekeeper/quarantine results on the
   test system rather than claiming universal launch permission.
5. Run the copy with `QT_DEBUG_PLUGINS=1` and disposable application data/config.
   On Windows override LOCALAPPDATA in the child environment; on Linux use isolated
   XDG_DATA_HOME/XDG_CONFIG_HOME/MPLCONFIGDIR. For Mac use a disposable OS user,
   because overriding XDG variables does not isolate Application Support. Keep
   actual saved results untouched. Demonstrate startup plus representative Qt
   rendering and record which replaced libraries actually loaded, versions/hashes,
   diagnostics and exit status. Repeat with a deliberately identifiable compatible
   library change; successful launch of the original bundle proves nothing here.

If replacement cannot be made runnable, provide and test the complete source
rebuild/relink route and any required installation/object materials instead of
claiming replacement works. Current native replacement exercises are **NOT RUN**.
No test result in this preparation grants binary distribution approval.

Primary references: [Qt configure](https://doc.qt.io/qt-6/configure-options.html),
[PyQt source installation](https://www.riverbankcomputing.com/static/Docs/PyQt6/installation.html),
[Qt obligations](https://www.qt.io/development/open-source-lgpl-obligations).
