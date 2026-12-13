# MONet GUI source delivery and library replacement

This guide is for recipients who want to find the matching source or use
compatible modified libraries, and for distributors who need to supply and
verify that source and replacement route. Use it with the source and build
information that accompany your desktop package.

Retain the original GPL, LGPL and third-party texts. Users may modify and
rebuild compatible libraries, run the resulting application and exercise
applicable reverse-engineering rights for debugging those modifications.

## Find the matching source

Consult `source-index.json` in the release's dependency source
archive. Use the application source archive that the release identifies
for your binaries. Verify the archive and package hashes against the release's
`SHA256SUMS`. On Linux use `sha256sum -c SHA256SUMS`, and on macOS use
`shasum -a 256 -c SHA256SUMS`. In PowerShell, compare the listed hashes with
`(Get-FileHash -Algorithm SHA256 <file>).Hash.ToLowerInvariant()`.

The bundled [reference source index](source-index.json) describes an earlier
build. Use the release-specific index to identify the source, patches, notices
and native components for your package. The compile-time `QT_VERSION_STR` and
runtime `qVersion()` are separate version checks.

For distribution, record the actual build commit, binary and report hashes,
dependency lock files, Python version and build metadata. Supply the matching
application source, build and installation instructions, and the applicable
dependency sources, patches and configuration through durable access alongside
the binaries. Later documentation edits can change the source tree. Keep the
archive corresponding to the distributed binary tied to its build revision.

## Identify the libraries in your package

Use the artifact's `legal/manifest.json`, its native build and legal inventory
reports, and the notices distributed with it. Match distributed files to the
applicable license and exception texts, source, patches and build configuration.
The native workflow can collect evidence with `upload_artifacts=false`, including
`legal-inventory.json`, `build-metadata.json`, `release-gaps.json` and report
hashes. The inventories distinguish installed tools from collected files.

If a Linux library comes from a distribution package, use the exact source
package and version, including the original tarball and distribution patches or
packaging recipes. For Debian and Ubuntu packages, use
`apt-get source PACKAGE=SOURCE_VERSION` with the matching source repositories.
Qt's bundled codecs, OpenSSL, NumPy's BLAS and Fortran runtimes, Pillow codecs,
Python and native plugins can carry terms distinct from their parent package.
Retain the applicable notices and exceptions. For a compatible Qt rebuild, use
the release-specific source and configuration information and inspect the
actual wheel and collected files for the required modules, ABI and linkage.

## Rebuild a compatible shared Qt and PyQt

Use a disposable build area, the matching native architecture, and the compiler,
SDK/deployment target and module/features determined from the actual vendor build.
Windows requires a suitable MSVC developer shell; Linux requires the applicable
compiler/development libraries; Macs require matching Xcode/SDK. CMake and Ninja
are Qt build tools, not new MONet runtime dependencies.

This example configures an out-of-tree Qt 6.12.1 build. Apply the relevant
patches and use the architecture, ABI, modules, features and linkage options
required by your package.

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

Create a matching CPython virtual environment. PyQt6 6.12.0 requires
`sip >=6.17,<7` and `PyQt-builder >=1.20,<2` to build from source. Install the
indexed versions and their build dependencies, then build the indexed PyQt6-sip
sdist. From the extracted PyQt6 6.12.0 directory, run `sip-install` with your Qt:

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
   different platform's wheel.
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
   Preserve required entitlements and links.
   Check launch on the target system because Gatekeeper can restrict
   unnotarized and quarantined bundles.
5. Run the copy with `QT_DEBUG_PLUGINS=1` and disposable application data/config.
   On Windows override LOCALAPPDATA in the child environment; on Linux use isolated
   XDG_DATA_HOME/XDG_CONFIG_HOME/MPLCONFIGDIR. For Mac use a disposable OS user,
   because overriding XDG variables does not isolate Application Support. Keep
   actual saved results untouched. Demonstrate startup plus representative Qt
   rendering and record which replaced libraries actually loaded, versions/hashes,
   diagnostics and exit status. Repeat with a deliberately identifiable compatible
   library change to verify that the application actually loads the replacement.

If the bundle layout prevents in-place replacement, use the applicable source
rebuild or relink route with the required installation and object materials.
When distributing a bundle, verify that the route supplied for it works.

See [Qt configure](https://doc.qt.io/qt-6/configure-options.html),
[PyQt source installation](https://www.riverbankcomputing.com/static/Docs/PyQt6/installation.html),
[Qt obligations](https://www.qt.io/development/open-source-lgpl-obligations).
