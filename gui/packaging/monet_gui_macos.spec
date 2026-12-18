# Native architecture-specific macOS app; run build_macos.py.
import os
import platform
import tomllib
import sys
from pathlib import Path

if sys.platform != 'darwin':
    raise SystemExit('Build macOS applications on a native macOS host.')
arch = os.environ.get('MONET_MACOS_ARCH', platform.machine())
if arch not in ('arm64', 'x86_64') or platform.machine() != arch:
    raise SystemExit('Use a native matching arm64 or x86_64 interpreter; no cross build.')

root = Path(SPECPATH).resolve().parents[1]
console = False
name = 'MONet-GUI'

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
# Shared build-only legal collection uses the actual Analysis file selection.
sys.path.insert(0, str(root / 'gui/packaging'))
from distribution_notices import collect_notice_datas
a.datas += collect_notice_datas(root, a, globals().get('workpath', root / 'build/notice-tests'))
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True, name=name,
    debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
    console=console, contents_directory='_internal',
    target_arch=arch, codesign_identity=None,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name=name)

gui_version = tomllib.loads((root/'gui/pyproject.toml').read_text())['project']['version']
app = BUNDLE(coll, name='MONet-GUI.app',
             icon=str(root / 'gui/packaging/monet.icns'),
             version=gui_version,
             bundle_identifier='org.monet.gui.internal',
             info_plist={'CFBundleDisplayName': 'MONet',
                         'CFBundleName': 'MONet',
                         'CFBundleVersion': gui_version,
                         'NSHighResolutionCapable': True})
