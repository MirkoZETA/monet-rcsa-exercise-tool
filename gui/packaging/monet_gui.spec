# Windows-only onedir recipe. Run through build_windows.ps1.
import os
import sys
from pathlib import Path

if sys.platform != 'win32':
    raise SystemExit('Build this Windows recipe on Windows with Python 3.12 x64.')

root = Path(SPECPATH).resolve().parents[1]
console = os.environ.get('MONET_BUILD_CONSOLE') == '1'
name = 'MONet-GUI-Console' if console else 'MONet-GUI'

a = Analysis(
    [str(root / 'gui/packaging/launch_gui.py')],
    pathex=[str(root / 'gui/src')],
    binaries=[],
    datas=[
        (str(root / 'backend_contract.json'), '.'),
        (str(root / 'backend_contract.schema.json'), '.'),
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
