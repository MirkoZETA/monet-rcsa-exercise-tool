# Linux native onedir smoke recipe. See README.md; build on Linux only.
import os
import sys
from pathlib import Path

if sys.platform != 'linux':
    raise SystemExit('Build this native Linux recipe on Linux.')

root = Path(SPECPATH).resolve().parents[1]
console = True
name = 'MONet-GUI-Linux'

a = Analysis(
    [str(root / 'gui/packaging/launch_gui.py')],
    pathex=[str(root / 'gui/src')],
    binaries=[],
    datas=[
        (str(root / 'backend_contract.json'), '.'),
        (str(root / 'backend_contract.schema.json'), '.'),
        (str(root / 'gui/pyproject.toml'), '.'),
        (str(root / 'gui/src/monet_gui/ui/monet-mark.svg'), 'monet_gui/ui'),
    ],
    hiddenimports=[
        'matplotlib.backends.backend_qtagg', 'matplotlib.backends.backend_agg',
        'matplotlib.backends.backend_svg', 'matplotlib.backends.backend_pdf',
    ],
    hooksconfig={'matplotlib': {'backends': ['QtAgg', 'Agg', 'SVG', 'PDF']}},
    hookspath=[], runtime_hooks=[],
    excludes=['PyQt5', 'PySide2', 'PySide6', 'tkinter', 'pytest',
              'matplotlib.tests', 'numpy.tests'],
    noarchive=False,
)
# Conda Python's pyexpat can require symbols absent from the host libexpat.
# Keep the interpreter's library when available, rather than Analysis's host copy.
expat = Path(sys.base_prefix) / 'lib/libexpat.so.1'
if expat.is_file():
    a.binaries = [entry for entry in a.binaries if entry[0] != 'libexpat.so.1']
    a.binaries.append(('libexpat.so.1', str(expat.resolve()), 'BINARY'))
# Shared build-only legal collection uses the actual Analysis file selection.
sys.path.insert(0, str(root / 'gui/packaging'))
from distribution_notices import collect_notice_datas
a.datas += collect_notice_datas(root, a, globals().get('workpath', root / 'build/notice-tests'))
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True, name=name,
    debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
    console=console, contents_directory='_internal',
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name=name)
