# Third-party notices and distribution boundaries

Original GUI contributions are licensed under GPL-3.0-only;
see [LICENSING.md](LICENSING.md). Dependencies are installed separately when building from source;
the source allowlist does not vendor their Python code, native libraries or fonts.
A frozen package does redistribute collected components and needs their original
notices/texts and applicable source/replacement information inside or alongside
the complete package. This document is a concise inventory and release checklist,
not a substitute for those texts or a completed binary redistribution review.

## Backend and topology resources

The separately installed MONet backend retains its original MIT license. The GUI
invokes it through Docker and does not redistribute its topology JSON assets,
Topolib data copies or fallback manifest. Resource data is obtained from the
installed contract-pinned image and retained in an image-scoped local user cache.
This is not a grant of dataset rights or permission to redistribute cached data.

The bootstrap catalog omits Germany-50nodes. No runtime blocklist exists: existing
active/previous contracts and future compatible catalogs retain the normal
contract lifecycle. The earlier SNDlib/DT-50 provenance question remains unresolved;
removing GUI-distributed copies does not settle upstream rights, authorize Docker
image redistribution or permit copying historical test fixtures into a release.
General dependency notices below remain required for the GUI binaries.

## Runtime components observed in an existing Linux frozen package

The executable archive, collected files and build-version evidence were inspected
without launching or rebuilding the application. This reference uses CPython
3.13.18; it is not an exact inventory of Windows/macOS packages. Native lock files
can select different versions, so repeat notice checks on each final archive.

| Component | Reference version | License/notice family to retain |
| --- | --- | --- |
| PyQt6 | 6.12.0 | GPL-3.0-only; Riverbank copyright/license. |
| Qt runtime | 6.12.0 | LGPLv3 for the observed wheel; inspect module/plugin-specific and incorporated third-party terms. |
| PyQt6-sip | 13.13.0 | BSD-2-Clause. |
| Matplotlib | 3.11.2 | Matplotlib license agreement plus bundled notices and DejaVu/STIX font licenses. |
| NumPy | 2.5.4 | NumPy and incorporated BSD/MIT/0BSD/Zlib/CC0 notices; bundled OpenBLAS/LAPACK and GCC runtime exception texts. |
| Pillow | 13.0.0 | MIT-CMU plus actually collected codec/library notices. |
| contourpy / cycler / kiwisolver | 1.4.0 / 0.12.1 / 1.5.1 | Original BSD-style notices. |
| fonttools | 4.68.0 | MIT and applicable bundled notices. |
| packaging | 26.4 | Apache-2.0 or BSD-2-Clause terms and incorporated notices. |
| pyparsing / python-dateutil | 3.3.3 / 4.0.0 | MIT / BSD-3-Clause and incorporated notices. |
| CPython and native libraries | Per artifact | PSF and incorporated-runtime licenses; exact shipped native-library terms. |

Actual collected native components include Qt libraries/plugins, OpenSSL,
FreeType, expat, X11/Wayland/GLib-related libraries, OpenBLAS, libgfortran/quadmath,
and Pillow image codecs (including JPEG, TIFF, WebP, AVIF, OpenJPEG, LCMS and
compression libraries). A pip dependency list alone does not cover these files.
Do not infer permission or source obligations from the filename alone.

Current recipes collect available original notices, including font redistribution
README conditions as well as principal license texts, through one shared
build-time helper, based on files actually selected by PyInstaller. Each new
package contains a hash-verified `legal/manifest.json`; unavailable attribution
and source/replacement obligations remain items requiring review before
distribution; the generated manifest is not a compliance determination.

PyInstaller, hooks-contrib, altgraph and platform-specific macholib/pefile/
pywin32-ctypes are build tools, not application imports in the inspected archive.
PyInstaller's bootloader/runtime hooks are present: consider its
[license exception](https://pyinstaller.org/en/stable/license.html), rather than
assuming every build dependency is shipped. setuptools was absent from the
reference archive. tzdata is in native locks but was not collected in this
reference; inspect each final package instead of treating its installation as
proof of redistribution. SciPy was neither installed nor included in the inspected
reference archive. NumPy's `libscipy_openblas` filename denotes its bundled BLAS
library, not a bundled SciPy Python distribution. The shared collector includes
SciPy notices only if a future build actually selects SciPy files.

## Before distributing frozen binaries

1. Tie the complete archive to the reviewed public source commit and build scripts.
   Include approved GUI license/scope and applicable dependency copyright notices,
   original full license/exception texts and font/native-library notices.
2. Provide the corresponding source and build/install information required for
   the covered work, including applicable PyQt/Qt source access. A GUI-only source
   ZIP or an unverified upstream link is not automatically sufficient.
3. For LGPL Qt and other affected libraries, preserve users' replacement/relink
   rights and necessary installation information. Do not add restrictions that
   negate them; verify the actual collected libraries and platform bundle layout.
4. Check exact Windows/macOS archives and Linux native dependencies, including
   Python distribution-specific terms. Record what was actually shipped; retain
   required upstream notices. A local smoke build does not qualify every native
   platform or resolve source/replacement duties.

Useful primary guidance: [PyQt licensing](https://www.riverbankcomputing.com/software/pyqt/),
[Qt obligations](https://www.qt.io/development/open-source-lgpl-obligations),
[Matplotlib license](https://matplotlib.org/stable/project/license.html),
[Python license](https://docs.python.org/3/license.html).

Prepared source checksums and library replacement/rebuild instructions accompany
this document under [packaging/rebuild-and-replace.md](packaging/rebuild-and-replace.md).
They identify prepared upstream materials and outstanding native evidence; their
presence does not establish that binary redistribution obligations are complete.
