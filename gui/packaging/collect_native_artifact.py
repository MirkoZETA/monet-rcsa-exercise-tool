"""Inspect and archive ONLY a requested native app, with a compact qualification manifest."""
import argparse
from base64 import urlsafe_b64encode
import csv
import hashlib
from importlib.metadata import version, distributions
import json
import os
from pathlib import Path, PurePosixPath
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import tarfile
import time
import tomllib
from urllib.parse import unquote, urlsplit


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


WINDOWS_RUNTIME = {
    'minimum_os': 'Windows 10 version 1809 or later / Windows 11',
    'architecture': 'x86_64',
    'redistributable': 'Microsoft Visual C++ v14 Redistributable x64',
    'minimum_version': '14.52.37025.0',
    'download_url': 'https://aka.ms/vc14/vc_redist.x64.exe',
}
DELVEWHEEL_VERSION = '1.13.4'
DELVEWHEEL_WHEEL_SHA256 = '30bf2b6397e33a2523abf0a318eeb2bfa4960d3ce543c7bf65097fa8c981010f'
NUMPY_WHEEL_SHA256 = 'a7b1b6353e36a7e50de2973a38d705c88ee93adcf120673cee7f45a4a3fa223a'
NUMPY_ALIAS = 'msvcp140-a4c2229bdc2a2a630acdc095b4d86008.dll'
NUMPY_ALIAS_PATH = 'numpy.libs/' + NUMPY_ALIAS
NUMPY_RECORD = 'numpy-2.5.4.dist-info/RECORD'
NUMPY_EXTENSIONS = {
    'numpy/_core/_multiarray_umath.cp312-win_amd64.pyd': (
        '9c10617e66e992b5ac6d9f78fe7cedd0011618e1c2f89d09a185bb63073e2c90',
        'a0d7f10e1c905e08c3b54352cc3285971639885c056592f2a5c38e308a21d691',
    ),
    'numpy/fft/_pocketfft_umath.cp312-win_amd64.pyd': (
        '4f008612d6b9e2ab3820ee17a1c758c499e45e80a36764c9dfb7bf304b066f03',
        '7ae025b20197e6095e779ea193d0711e7daa913ed59422c0e08d4f9e0b0159c1',
    ),
}
# Exact SDK forwarders in the accepted Windows archive.
WINDOWS_UCRT = frozenset({
    'api-ms-win-core-console-l1-1-0.dll',
    'api-ms-win-core-datetime-l1-1-0.dll',
    'api-ms-win-core-debug-l1-1-0.dll',
    'api-ms-win-core-errorhandling-l1-1-0.dll',
    'api-ms-win-core-fibers-l1-1-0.dll',
    'api-ms-win-core-fibers-l1-1-1.dll',
    'api-ms-win-core-file-l1-1-0.dll',
    'api-ms-win-core-file-l1-2-0.dll',
    'api-ms-win-core-file-l2-1-0.dll',
    'api-ms-win-core-handle-l1-1-0.dll',
    'api-ms-win-core-heap-l1-1-0.dll',
    'api-ms-win-core-interlocked-l1-1-0.dll',
    'api-ms-win-core-kernel32-legacy-l1-1-1.dll',
    'api-ms-win-core-libraryloader-l1-1-0.dll',
    'api-ms-win-core-localization-l1-2-0.dll',
    'api-ms-win-core-memory-l1-1-0.dll',
    'api-ms-win-core-namedpipe-l1-1-0.dll',
    'api-ms-win-core-processenvironment-l1-1-0.dll',
    'api-ms-win-core-processthreads-l1-1-0.dll',
    'api-ms-win-core-processthreads-l1-1-1.dll',
    'api-ms-win-core-profile-l1-1-0.dll',
    'api-ms-win-core-rtlsupport-l1-1-0.dll',
    'api-ms-win-core-string-l1-1-0.dll',
    'api-ms-win-core-synch-l1-1-0.dll',
    'api-ms-win-core-synch-l1-2-0.dll',
    'api-ms-win-core-sysinfo-l1-1-0.dll',
    'api-ms-win-core-sysinfo-l1-2-0.dll',
    'api-ms-win-core-timezone-l1-1-0.dll',
    'api-ms-win-core-util-l1-1-0.dll',
    'api-ms-win-crt-conio-l1-1-0.dll',
    'api-ms-win-crt-convert-l1-1-0.dll',
    'api-ms-win-crt-environment-l1-1-0.dll',
    'api-ms-win-crt-filesystem-l1-1-0.dll',
    'api-ms-win-crt-heap-l1-1-0.dll',
    'api-ms-win-crt-locale-l1-1-0.dll',
    'api-ms-win-crt-math-l1-1-0.dll',
    'api-ms-win-crt-private-l1-1-0.dll',
    'api-ms-win-crt-process-l1-1-0.dll',
    'api-ms-win-crt-runtime-l1-1-0.dll',
    'api-ms-win-crt-stdio-l1-1-0.dll',
    'api-ms-win-crt-string-l1-1-0.dll',
    'api-ms-win-crt-time-l1-1-0.dll',
    'api-ms-win-crt-utility-l1-1-0.dll',
    'ucrtbase.dll',
})
WINDOWS_RUNTIME_PATHS = WINDOWS_UCRT | {
    'vcruntime140.dll', 'vcruntime140_1.dll', NUMPY_ALIAS_PATH,
    *('pyqt6/qt6/bin/' + name for name in (
        'msvcp140.dll', 'msvcp140_1.dll', 'msvcp140_2.dll', 'vcruntime140.dll', 'vcruntime140_1.dll')),
}


def is_windows_runtime_file(name):
    name = name.casefold()
    return name in WINDOWS_UCRT or re.fullmatch(
        r'(?:msvcp140|vcruntime140|concrt140|vccorlib140|vcomp140|vcamp140|mfc140|mfcm140)[a-z0-9_-]*\.dll',
        name,
    ) is not None


def filter_windows_runtime(rows):
    retained = []
    removed = {}
    for destination, source, kind in rows:
        path = PurePosixPath(destination.replace('\\', '/')).as_posix().casefold()
        if path in WINDOWS_RUNTIME_PATHS:
            removed[path] = sha(Path(source))
        elif is_windows_runtime_file(PurePosixPath(path).name):
            raise RuntimeError(f'Unexpected Microsoft runtime at {destination}. Review its provenance before filtering.')
        else:
            retained.append((destination, source, kind))
    return retained, removed


def pe_imports(path):
    import pefile

    with pefile.PE(str(path), fast_load=True) as image:
        directories = ('IMAGE_DIRECTORY_ENTRY_IMPORT', 'IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT')
        image.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY[k] for k in directories])
        imports = [
            (kind, entry.dll.decode('ascii').lower(), tuple((symbol.name, symbol.ordinal) for symbol in entry.imports))
            for kind in ('DIRECTORY_ENTRY_IMPORT', 'DIRECTORY_ENTRY_DELAY_IMPORT')
            for entry in getattr(image, kind, ())
        ]
        return imports, image.OPTIONAL_HEADER.DATA_DIRECTORY[4].Size


def numpy_transformation():
    return {
        'wheel': 'numpy-2.5.4-cp312-cp312-win_amd64.whl',
        'wheel_sha256': NUMPY_WHEEL_SHA256,
        'tool': 'delvewheel',
        'tool_version': DELVEWHEEL_VERSION,
        'tool_wheel_sha256': DELVEWHEEL_WHEEL_SHA256,
        'command': ['replace-needed', '-change', NUMPY_ALIAS, 'msvcp140.dll'],
        'extensions': {p: {'original_sha256': a, 'modified_sha256': b} for p, (a, b) in NUMPY_EXTENSIONS.items()},
    }


def prepare_windows_numpy(analysis, work, notices):
    """Edit bundle copies of the locked wheel's two extensions and their RECORD."""
    if version('numpy') != '2.5.4' or version('delvewheel') != DELVEWHEEL_VERSION:
        raise RuntimeError('Unexpected NumPy or delvewheel version for the Windows runtime transformation.')
    work.mkdir(parents=True, exist_ok=True)
    by_path = {d.replace('\\', '/'): Path(s) for d, s, _ in analysis.binaries}
    patched = {}
    for path, (original, expected) in NUMPY_EXTENSIONS.items():
        source = by_path[path]
        if sha(source) != original:
            raise RuntimeError(f'NumPy extension differs from the verified wheel: {path}')
        before, signed = pe_imports(source)
        if signed or not any(name == NUMPY_ALIAS for _, name, _ in before):
            raise RuntimeError(f'Unexpected NumPy import or signature: {path}')
        target = work / source.name
        shutil.copyfile(source, target)
        subprocess.run([sys.executable, '-I', '-m', 'delvewheel',
                        *numpy_transformation()['command'], str(target)], check=True)
        desired = [(kind, 'msvcp140.dll' if name == NUMPY_ALIAS else name, symbols)
                   for kind, name, symbols in before]
        if pe_imports(target) != (desired, 0) or sha(target) != expected:
            raise RuntimeError(f'Unexpected result from delvewheel: {path}')
        patched[path] = target

    # This wheel adds numpy.libs as a search directory and has no load-order
    # list. Refuse a different loading setup that names the omitted DLL.
    first_extension = next(iter(NUMPY_EXTENSIONS))
    site = by_path[first_extension].parents[2]
    for folder in (site/'numpy', site/'numpy.libs'):
        for file in folder.rglob('*'):
            if file.is_file() and (file.suffix == '.py' or '.load-order' in file.name):
                if NUMPY_ALIAS.encode() in file.read_bytes().lower():
                    raise RuntimeError(f'Stale NumPy loading reference: {file.name}')

    records = [Path(s) for d, s, _ in analysis.datas if d.replace('\\', '/') == NUMPY_RECORD]
    if len(records) != 1:
        raise RuntimeError('Expected exactly one collected NumPy RECORD.')
    with records[0].open(encoding='utf-8', newline='') as stream:
        rows = list(csv.reader(stream))
    by_name = {row[0]: row for row in rows}
    if not {NUMPY_ALIAS_PATH, *patched} <= by_name.keys():
        raise RuntimeError('NumPy RECORD is missing verified inputs.')
    target = work/'RECORD'
    with target.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        for row in rows:
            path = row[0]
            if path == NUMPY_ALIAS_PATH:
                continue
            if path in patched:
                digest = urlsafe_b64encode(bytes.fromhex(sha(patched[path]))).decode().rstrip('=')
                row = [path, 'sha256=' + digest, patched[path].stat().st_size]
            writer.writerow(row)

    # Keep NumPy ownership from the installed wheel and record the shipped hashes.
    manifest = Path(next(s for d, s, _ in notices if d == 'legal/manifest.json'))
    inventory = json.loads(manifest.read_text(encoding='utf-8'))
    for entry in inventory['native_libraries']:
        if entry['path'] in patched:
            entry['sha256'] = sha(patched[entry['path']])
    manifest.write_text(json.dumps(inventory, indent=2) + '\n', encoding='utf-8')
    analysis.binaries = [(d, str(patched.get(d.replace('\\', '/'), s)), k) for d, s, k in analysis.binaries]
    analysis.datas = [(d, str(target) if d.replace('\\', '/') == NUMPY_RECORD else s, k)
                      for d, s, k in analysis.datas]


def inspect_windows_runtime(bundle):
    info = json.loads((bundle/'build-info.json').read_text(encoding='utf-8-sig'))
    internal = bundle/'_internal'
    recorded = json.loads((internal/'windows-runtime.json').read_text(encoding='utf-8'))
    keys = ('windows_runtime', 'numpy_runtime_transformation', 'removed_runtime_files')
    if recorded != {key: info.get(key) for key in keys}:
        raise RuntimeError('Windows runtime metadata differs from the packaging record.')
    if info.get('windows_runtime') != WINDOWS_RUNTIME or info.get('numpy_runtime_transformation') != numpy_transformation():
        raise RuntimeError('Missing or inconsistent Windows runtime metadata.')
    removed = recorded['removed_runtime_files']
    if not isinstance(removed, dict) or not removed.keys() <= WINDOWS_RUNTIME_PATHS or any(
        not isinstance(value, str) or re.fullmatch(r'[0-9a-f]{64}', value) is None
        for value in removed.values()
    ):
        raise RuntimeError('Unexpected removed Windows runtime records.')
    for path in bundle.rglob('*'):
        if path.name.casefold() in {'launch-monet-gui.cmd', 'launch-monet-gui.exe', 'windows-launcher.json'}:
            raise RuntimeError(f'Obsolete Windows launcher file: {path.relative_to(bundle)}')
        if is_windows_runtime_file(path.name) or path.name.casefold() == 'vc_redist.x64.exe':
            raise RuntimeError(f'Unexpected bundled Microsoft runtime: {path.relative_to(bundle)}')
        if path.suffix.casefold() in ('.pyd', '.dll', '.exe'):
            if any(name == NUMPY_ALIAS for _, name, _ in pe_imports(path)[0]):
                raise RuntimeError(f'Stale NumPy runtime import: {path.relative_to(bundle)}')
        elif '.load-order' in path.name and NUMPY_ALIAS.encode() in path.read_bytes().lower():
            raise RuntimeError(f'Stale NumPy load order: {path.relative_to(bundle)}')
    for path, (_, expected) in NUMPY_EXTENSIONS.items():
        if sha(internal/path) != expected:
            raise RuntimeError(f'Bundled NumPy extension differs from verified transformation: {path}')
    with (internal/NUMPY_RECORD).open(encoding='utf-8', newline='') as stream:
        records = {row[0]: row[1:] for row in csv.reader(stream)}
    if NUMPY_ALIAS_PATH in records:
        raise RuntimeError('Stale NumPy RECORD entry for removed runtime.')
    for path, (_, expected) in NUMPY_EXTENSIONS.items():
        digest = urlsafe_b64encode(bytes.fromhex(expected)).decode().rstrip('=')
        if records.get(path) != ['sha256=' + digest, str((internal/path).stat().st_size)]:
            raise RuntimeError(f'Bundled NumPy RECORD does not identify modified file: {path}')
    return info


def inspect_bundle(bundle,root,mac=False,*,system=None):
    system = system or ('darwin' if mac else 'win32')
    contract=json.loads((root/'backend_contract.json').read_text())
    # Reuse production validation, including the eleven presentation definitions.
    sys.path.insert(0,str(root/'gui/src'))
    from monet_gui.backend_contract import parse_contract
    validated = parse_contract(json.dumps(contract).encode(), require_topology=True)
    if (contract['backend']['release'] != '0.3.1'
            or contract['result_profile'] != 'monet-reports/0.3.0'
            or len(validated.plots) != 11
            or len(validated.choices('spectrum_allocation')) != 5
            or len(validated.choices('network')) != 8):
        raise RuntimeError('Unexpected production v0.3.1 catalog.')
    required=['backend_contract.json','backend_contract.schema.json','pyproject.toml','monet-mark.svg','matplotlibrc',
              {'darwin':'libqcocoa.dylib','win32':'qwindows.dll','linux':'libqxcb.so'}[system]]
    located={}
    for name in required:
        matches=[p for p in bundle.rglob(name) if p.is_file()]
        if not matches:raise RuntimeError(f'Missing bundle resource: {name}')
        located[name]=matches[0]
    if sha(located['backend_contract.json'])!=sha(root/'backend_contract.json'):
        raise RuntimeError('Bundled production contract differs.')
    if sha(located['backend_contract.schema.json'])!=sha(root/'backend_contract.schema.json'):
        raise RuntimeError('Bundled schema differs.')
    for name, source in [('pyproject.toml', root/'gui/pyproject.toml'),
                         ('monet-mark.svg', root/'gui/src/monet_gui/ui/monet-mark.svg')]:
        if sha(located[name]) != sha(source):
            raise RuntimeError(f'Bundled {name} differs.')
    if system == 'darwin':
        info = plistlib.loads((bundle/'Contents/Info.plist').read_bytes())
        icon = bundle/'Contents/Resources/monet.icns'
        version = tomllib.loads((root/'gui/pyproject.toml').read_text())['project']['version']
        if (info.get('CFBundleDisplayName') != 'MONet'
                or info.get('CFBundleName') != 'MONet'
                or info.get('CFBundleVersion') != version
                or info.get('CFBundleShortVersionString') != version
                or info.get('CFBundleIconFile') != icon.name
                or not icon.is_file() or sha(icon) != sha(root/'gui/packaging/monet.icns')):
            raise RuntimeError('macOS bundle identity, version or icon differs.')
        located[icon.name] = icon
    if any(bundle.rglob('fallback_manifest.json')) or any(bundle.rglob('resources/topologies/*.json')):
        raise RuntimeError('Backend topology data must not be bundled with the GUI.')
    inspect_notices(bundle, root)
    return contract,located


def inspect_documentation_links(bundle, directory):
    """Check local file targets in authored bundled legal Markdown, without I/O to URLs.

    Covers inline/image links and reference definitions used by these documents.
    Fragments and external URLs are not checked; fenced examples are not links.
    Third-party license texts are retained verbatim, outside this authored tree.
    """
    for document in sorted(directory.rglob('*.md')):
        text = document.read_text(encoding='utf-8')
        text = re.sub(r'^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?^ {0,3}\1[^\n]*$',
                      '', text, flags=re.MULTILINE | re.DOTALL)
        targets = re.findall(r'!?\[[^\]\n]*\]\(\s*(<[^>\n]+>|[^\s)]+)', text)
        targets += re.findall(r'^ {0,3}\[[^\]\n]+\]:\s*(<[^>\n]+>|\S+)',
                              text, flags=re.MULTILINE)
        for target in targets:
            url = urlsplit(target.strip('<>'))
            if url.scheme or url.netloc or not url.path:
                continue
            relative = unquote(url.path)
            path = (document.parent / relative).resolve()
            if (PurePosixPath(relative).is_absolute() or '\\' in relative
                    or not path.is_relative_to(bundle.resolve()) or not path.is_file()):
                raise RuntimeError(f'Broken bundled documentation link: '
                                   f'{document.relative_to(bundle)} -> {target}')


def inspect_notices(bundle, root):
    candidates = sorted(p for p in bundle.rglob('legal/manifest.json') if p.is_file())
    if not candidates:
        raise RuntimeError('Missing legal/manifest.json')
    manifest_path = candidates[0]
    inventory = json.loads(manifest_path.read_text())
    if inventory.get('format') != 'monet-distribution-notices/1':
        raise RuntimeError('Unsupported notice inventory')
    base = manifest_path.parent.parent
    listed = {entry['path'] for entry in inventory['files']}
    if len(listed) != len(inventory['files']):
        raise RuntimeError('Duplicate legal inventory path')
    for entry in inventory['files']:
        name = PurePosixPath(entry['path'])
        if not name.parts or name.is_absolute() or '..' in name.parts or name.parts[0] != 'legal':
            raise RuntimeError('Unsafe legal inventory path')
        path = base.joinpath(*name.parts)
        if not path.resolve().is_relative_to(bundle.resolve()) or not path.is_file() or sha(path) != entry['sha256']:
            raise RuntimeError('Missing or changed legal file: ' + str(name))
    for relative in ('LICENSE', 'LICENSING.md', 'THIRD_PARTY_NOTICES.md',
                     'packaging/rebuild-and-replace.md', 'packaging/source-index.json'):
        path = base / 'legal/gui' / relative
        if 'legal/gui/' + relative not in listed:
            raise RuntimeError('GUI legal file is missing from inventory: ' + relative)
        if not path.is_file() or sha(path) != sha(root/'gui'/relative):
            raise RuntimeError('GUI legal resources differ: ' + relative)
    inspect_documentation_links(bundle, base / 'legal/gui')
    return inventory


def archive_bundle(bundle, out, gui_version, arch, system):
    label = {'darwin':'macos', 'linux':'linux'}[system]
    extension = '.tar.gz' if system == 'linux' else '.zip'
    archive = out / f'MONet-GUI-{gui_version}-{label}-{arch}{extension}'
    if system == 'darwin':
        subprocess.run(['ditto','-c','-k','--sequesterRsrc','--keepParent',str(bundle),str(archive)],check=True)
    else:
        with tarfile.open(archive, 'w:gz', dereference=False) as stream:
            stream.add(bundle, arcname=bundle.name)
    return archive


def probe(executable,contract):
    # Opt-in CI-only import/Qt/startup check. Deliberately no Docker on PATH.
    if os.environ.get('GITHUB_ACTIONS')!='true':
        raise RuntimeError('Frozen probe is restricted to disposable GitHub runners.')
    with tempfile.TemporaryDirectory(prefix='monet-native-smoke-') as temporary:
        base=Path(temporary);env=dict(os.environ,QT_QPA_PLATFORM='offscreen',PATH=str(base),
            LOCALAPPDATA=str(base/'data'),XDG_DATA_HOME=str(base/'data'),
            XDG_CONFIG_HOME=str(base/'config'),MPLCONFIGDIR=str(base/'matplotlib'))
        active=(Path.home()/'Library/Application Support/MONet GUI/contracts/active.json'
                if sys.platform=='darwin' else base/'data/MONet GUI/contracts/active.json')
        if active.exists():return {'status':'NOT RUN','reason':'Existing active contract; refusing user-data mutation.'}
        log=base/'startup.log'
        with log.open('wb') as stream:
            process=subprocess.Popen([str(executable)],cwd=base,env=env,stdout=stream,stderr=stream)
            try:
                try:process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    if not active.is_file() or json.loads(active.read_text())!=contract:
                        raise RuntimeError('Frozen process did not initialize expected contract.')
                    return {'status':'PASS','scope':'20-second Qt/import/startup-error-window probe; Docker deliberately absent; no interactive GUI qualification'}
                raise RuntimeError(f'Frozen executable exited early ({process.returncode}): '+log.read_text(errors='replace')[-3000:])
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:process.wait(timeout=5)
                    except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)


def qualify_windows_installer(installer, bundle, notices, contract):
    if os.environ.get('GITHUB_ACTIONS') != 'true' or sys.platform != 'win32':
        raise RuntimeError('Installer qualification is restricted to disposable GitHub Windows runners.')
    shortcuts = (Path(os.environ['APPDATA'])/'Microsoft/Windows/Start Menu/Programs/MONet.lnk',
                 Path.home()/'Desktop/MONet.lnk')
    if any(link.exists() for link in shortcuts):
        raise RuntimeError('Refusing to overwrite an existing MONet shortcut.')
    expected = {p.relative_to(bundle).as_posix(): sha(p) for p in bundle.rglob('*') if p.is_file()}
    expected[notices.name] = sha(notices)
    with tempfile.TemporaryDirectory(prefix='monet-windows-install-') as temporary:
        work = Path(temporary)
        installed = work/'Installed MONet GUI'
        settings = work/'user settings.txt'
        saved = work/'saved simulation.txt'
        for sentinel in (settings, saved):
            sentinel.write_bytes(b'preserve my data')
        silent = ['/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART']
        uninstall = installed/'unins000.exe'
        command = [str(installer), *silent, '/SP-', '/TASKS=desktopicon', f'/DIR={installed}']
        try:
            subprocess.run(command, cwd=work, check=True, timeout=180)
            actual = {p.relative_to(installed).as_posix(): sha(p) for p in installed.rglob('*')
                      if p.is_file() and p not in (uninstall, installed/'unins000.dat')}
            if actual != expected or not all(link.is_file() for link in shortcuts):
                raise RuntimeError('Installed payload differs from the onedir bundle or shortcuts are missing.')
            inspect_windows_runtime(installed)
            startup = probe(installed/'MONet-GUI.exe', contract)
            if startup['status'] != 'PASS':
                raise RuntimeError(f'Installed GUI startup did not pass: {startup}')
            export = installed/'example-export.txt'
            export.write_bytes(b'preserve my data')
            subprocess.run(command, cwd=work, check=True, timeout=180)
            if export.read_bytes() != b'preserve my data':
                raise RuntimeError('Upgrade did not preserve the untracked export.')
        finally:
            if uninstall.is_file():
                subprocess.run([str(uninstall), *silent], cwd=work, check=True, timeout=180)
                # The temporary second phase removes the original uninstaller after it exits.
                deadline = time.monotonic() + 10
                while uninstall.exists() and time.monotonic() < deadline:
                    time.sleep(0.1)
        if (any((installed/name).exists() for name in expected) or uninstall.exists() or
                any(link.exists() for link in shortcuts) or
                any(p.read_bytes() != b'preserve my data' for p in (settings, saved, export))):
            raise RuntimeError('Uninstall left application files or shortcuts, or changed user data.')
    return startup, {'status': 'PASS', 'installed_payload_files': len(expected),
                     'scope': 'Silent install with existing runtime, payload hashes, shortcuts, direct startup, '
                              'reinstall and uninstall with data sentinels. No interactive prerequisite test.'}


def write_release_reports(bundle, output, manifest, inventory):
    """Export only verified legal texts and JSON, never the application bundle."""
    report = output / 'reports'
    if report.exists():
        raise RuntimeError('Use a fresh report directory; refusing stale report contents.')
    legal_manifest = next(p for p in sorted(bundle.rglob('legal/manifest.json')) if p.is_file())
    base = legal_manifest.parent.parent
    # inspect_notices has validated paths/hashes before this function is called.
    for entry in inventory['files']:
        relative = PurePosixPath(entry['path'])
        if not relative.parts or relative.is_absolute() or '..' in relative.parts or relative.parts[0] != 'legal':
            raise RuntimeError('Unsafe legal report path')
        source = base.joinpath(*relative.parts)
        if sha(source) != entry['sha256']:
            raise RuntimeError('Legal report changed after inspection')
        destination = report.joinpath(*relative.parts)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
    report.mkdir(parents=True, exist_ok=True)
    if 'windows_installer' in manifest:
        notices = Path(__file__).with_name('windows-installer-notices.txt')
        shutil.copyfile(notices, report/notices.name)
    (report/'legal-inventory.json').write_text(json.dumps(inventory, indent=2)+'\n')
    (report/'build-metadata.json').write_text(json.dumps(manifest, indent=2)+'\n')
    gaps = {
        'distribution_approval': 'NOT GRANTED',
        'components_without_notice': [c['name'] for c in inventory['components'] if not c['notices']],
        'unattributed_native_libraries': [n['path'] for n in inventory['native_libraries'] if not n['package']],
        'native_libraries_without_version': [n['path'] for n in inventory['native_libraries'] if not n['package_version']],
        'python_notice_missing': not inventory['python']['notices'],
        'selected_components_requiring_source_review': [
            {'name': c['name'], 'version': c['version'],
             'license_expression': c['license_expression'], 'license_metadata': c['license_metadata']}
            for c in inventory['components']],
        'source_and_replacement_verification': 'UNVERIFIED: reconcile exact native inventories with source index and test replacement on each platform',
        'wheel_vendor_build_configuration': 'UNVERIFIED: exact Qt patches/configuration are not established by matching version numbers',
    }
    (report/'release-gaps.json').write_text(json.dumps(gaps, indent=2)+'\n')
    files = {p.relative_to(report).as_posix(): sha(p) for p in report.rglob('*') if p.is_file()}
    (report/'report-sha256.json').write_text(json.dumps(files, indent=2)+'\n')
    return report


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--bundle',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path);parser.add_argument('--arch',required=True)
    parser.add_argument('--probe',action='store_true')
    parser.add_argument('--reports-only',action='store_true',help='Inspect/probe and export legal/build reports without archiving executables.')
    parser.add_argument('--windows-installer', type=Path, help='Compiled Inno Setup executable and adjacent compiler receipt.')
    args=parser.parse_args()
    if args.windows_installer and sys.platform != 'win32':
        parser.error('Collect a Windows installer on a Windows build host.')
    if sys.platform == 'win32' and not args.reports_only and not args.windows_installer:
        parser.error('Windows package collection requires the compiled installer.')
    mac=sys.platform=='darwin'
    if sys.platform not in ('win32','darwin','linux'):parser.error('Collect on the matching native build host.')
    native={'amd64':'x86_64','x86_64':'x86_64','arm64':'arm64'}.get(platform.machine().lower())
    if native!=args.arch:parser.error('Build interpreter architecture does not match requested artifact.')
    root=Path(__file__).resolve().parents[2];bundle=args.bundle.resolve();out=args.output.resolve()
    if not bundle.is_dir() or out==bundle or out.is_relative_to(bundle):parser.error('Use an existing bundle and separate output directory.')
    executable=bundle/({'darwin':'Contents/MacOS/MONet-GUI','win32':'MONet-GUI.exe','linux':'MONet-GUI-Linux'}[sys.platform])
    if not executable.is_file():raise RuntimeError('Native executable missing.')
    contract,located=inspect_bundle(bundle,root,mac,system=sys.platform)
    legal = inspect_notices(bundle, root)
    windows_info = inspect_windows_runtime(bundle) if sys.platform == 'win32' else None
    out.mkdir(parents=True,exist_ok=True)
    signature={'status':'NOT RUN'}
    if mac:
        subprocess.run(['codesign','--verify','--deep','--strict','--verbose=2',str(bundle)],check=True)
        info=subprocess.run(['codesign','-dv','--verbose=4',str(bundle)],capture_output=True,text=True,check=True)
        signature={'status':'PASS','scope':'Ad-hoc code signature without Developer ID or notarization','details':info.stderr}
        arches=subprocess.check_output(['lipo','-archs',str(executable)],text=True).strip().split()
        if arches!=[args.arch]:raise RuntimeError(f'Unexpected binary architecture: {arches}')
        if not os.access(executable,os.X_OK):raise RuntimeError('App executable lacks executable permission.')
    gui_version=tomllib.loads((root/'gui/pyproject.toml').read_text())['project']['version']
    if args.windows_installer:
        installer = args.windows_installer.resolve()
        if installer.name != f'MONet-GUI-{gui_version}-windows-x86_64-Setup.exe':
            parser.error('Unexpected Windows installer filename.')
        notices = Path(__file__).with_name('windows-installer-notices.txt')
        recipe = Path(__file__).with_name('windows-installer.iss')
        receipt = json.loads(installer.with_suffix('.compiler.json').read_text(encoding='utf-8-sig'))
        installer_info = {'file': installer.name, 'sha256': sha(installer), 'compiler': receipt,
                          'recipe_sha256': sha(recipe), 'notices_sha256': sha(notices)}
        startup, qualification = (qualify_windows_installer(installer,bundle,notices,contract) if args.probe
                                  else ({'status':'NOT RUN'}, {'status':'NOT RUN'}))
        installer_info['qualification'] = qualification
        archive = None
        if not args.reports_only:
            archive = out/installer.name
            shutil.copyfile(installer,archive)
    else:
        startup=probe(executable,contract) if args.probe else {'status':'NOT RUN'}
        archive=None if args.reports_only else archive_bundle(bundle,out,gui_version,args.arch,sys.platform)
    from PyQt6.QtCore import QT_VERSION_STR,PYQT_VERSION_STR,qVersion
    manifest={'commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip(),
        'os':platform.platform(),'architecture':args.arch,'python':sys.version,'pyinstaller':version('pyinstaller'),
        'qt':QT_VERSION_STR,'qt_runtime':qVersion(),'pyqt':PYQT_VERSION_STR,'dependencies':sorted(f"{d.metadata['Name']}=={d.version}" for d in distributions()),
        'source_dirty':bool(subprocess.check_output(['git','status','--porcelain','--untracked-files=normal'],cwd=root,text=True).strip()),
        'dependency_locks':{p.name:sha(p) for p in (root/'gui/packaging').glob('requirements-*.lock')},
        'packaging_inputs':{p.name:sha(p) for p in (root/'gui/packaging').iterdir() if p.suffix in ('.py','.spec','.ps1','.ico','.icns')},
        'gui_version':gui_version,'legal_notice_integrity':'PASS','distribution_scope':legal['distribution_scope'],
        'contract_sha256':sha(root/'backend_contract.json'),'backend':contract['backend'],'image':contract['docker']['image'],
        'artifact':archive.name if archive else None,'artifact_sha256':sha(archive) if archive else None,'resources':{k:str(p.relative_to(bundle)) for k,p in located.items()},
        'build':{'status':'PASS'},'frozen_startup':startup,'signature':signature,
        'Docker_integration':{'status':'NOT RUN'},'end_to_end':{'status':'NOT RUN'}}
    if windows_info is not None:
        for key in ('windows_runtime', 'numpy_runtime_transformation', 'removed_runtime_files'):
            manifest[key] = windows_info[key]
    if args.windows_installer:
        manifest['windows_installer'] = installer_info
    write_release_reports(bundle,out,manifest,legal)
    if archive is not None:
        (out/(archive.name+'.manifest.json')).write_text(json.dumps(manifest,indent=2)+'\n')
        (out/(archive.name+'.sha256')).write_text(sha(archive)+'  '+archive.name+'\n')


if __name__ == '__main__':
    main()
