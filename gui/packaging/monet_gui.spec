# Windows-only onedir recipe. Run through build_windows.ps1.
import os
import sys
import json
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
# Remove verified app-local runtimes before building the legal inventory.
sys.path.insert(0, str(root / 'gui/packaging'))
from collect_native_artifact import (
    WINDOWS_RUNTIME, filter_windows_runtime, numpy_transformation, prepare_windows_numpy,
)
from distribution_notices import collect_notice_datas
work = Path(workpath)
a.binaries, removed_binaries = filter_windows_runtime(a.binaries)
a.datas, removed_data = filter_windows_runtime(a.datas)
notices = collect_notice_datas(root, a, workpath)
runtime_work = work / 'windows-runtime'
prepare_windows_numpy(a, runtime_work, notices)
metadata = runtime_work / 'windows-runtime.json'
metadata.write_text(json.dumps({
    'windows_runtime': WINDOWS_RUNTIME,
    'numpy_runtime_transformation': numpy_transformation(),
    'removed_runtime_files': dict(sorted((removed_binaries | removed_data).items())),
}, indent=2) + '\n', encoding='utf-8')
a.datas += notices + [('windows-runtime.json', str(metadata), 'DATA')]
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True, name=name,
    debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
    console=console, contents_directory='_internal',
    icon=str(root / 'gui/packaging/monet.ico'),
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name=name)
