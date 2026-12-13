# Third-party notices and distribution boundaries

This reference is for recipients checking notices and for maintainers preparing
to redistribute the GUI. It identifies third-party components, explains how
the app obtains topology data, and points to the records for a specific package.

Original GUI contributions are licensed under GPL-3.0-only;
see [LICENSING.md](LICENSING.md). Building from source installs dependencies
separately. Frozen packages include selected Python modules, native libraries
and fonts. Consult the package's original notices and the source and replacement
materials distributed with that release.

## Backend and topology resources

The separately installed MONet backend retains its original MIT license. The GUI
invokes it through Docker and does not redistribute its topology JSON assets,
Topolib data copies or fallback manifest. Resource data is obtained from the
installed contract-pinned image and retained in an image-scoped local user cache.
This is not a grant of dataset rights or permission to redistribute cached data.

The bundled contract omits Germany-50nodes. The provenance and redistribution
rights of the SNDlib/DT-50 data remain unresolved. Check dataset and Docker image
rights independently before redistributing either.

## Reference dependency inventory

This inventory describes an earlier Linux build with CPython 3.13.18. For the
shipped versions, native files and original notices, consult the inventory
and supplemental notices supplied with your release and platform.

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

The build collects available original notices for files selected by PyInstaller,
including font redistribution conditions and full license texts. The package's
`legal/manifest.json` records file hashes. Review missing attribution and
applicable source and replacement obligations before distribution.

PyInstaller, hooks-contrib, altgraph and platform-specific macholib/pefile/
pywin32-ctypes are build tools, not application imports in the inspected archive.
PyInstaller's bootloader/runtime hooks are present: consider its
[license exception](https://pyinstaller.org/en/stable/license.html), rather than
assuming every build dependency is shipped. setuptools was absent from the
reference archive. tzdata is in native locks but was not collected in this
reference; inspect each final package instead of treating its installation as
proof of redistribution. SciPy was absent from the reference archive. NumPy's `libscipy_openblas`
filename identifies its bundled BLAS library.

## Before distributing frozen binaries

1. Tie the complete archive to the actual build revision and build scripts.
   Include the GUI license and scope and applicable dependency copyright notices,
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

See the [source delivery and library replacement guide](packaging/rebuild-and-replace.md)
for checksum verification and instructions for compatible modified libraries.
