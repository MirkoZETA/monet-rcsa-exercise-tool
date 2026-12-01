"""Inspect and archive ONLY a requested native app, with a compact qualification manifest."""
import argparse
import hashlib
from importlib.metadata import version, distributions
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import tarfile
import tomllib
from urllib.parse import unquote, urlsplit


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def inspect_bundle(bundle,root,mac=False,*,system=None):
    system = system or ('darwin' if mac else 'win32')
    contract=json.loads((root/'backend_contract.json').read_text())
    # Reuse production validation, including the eleven presentation definitions.
    sys.path.insert(0,str(root/'gui/src'))
    from monet_gui.backend_contract import parse_contract
    validated=parse_contract(json.dumps(contract).encode())
    if (contract['backend']['release']!='0.3.0' or contract['result_profile']!='monet-reports/0.3.0'
            or len(validated.plots)!=11
            or len(validated.choices('spectrum_allocation'))!=5):
        raise RuntimeError('Unexpected production v0.3.0 catalog.')
    required=['backend_contract.json','backend_contract.schema.json','matplotlibrc',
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
    label = {'win32':'windows', 'darwin':'macos', 'linux':'linux'}[system]
    extension = '.tar.gz' if system == 'linux' else '.zip'
    archive = out / f'MONet-GUI-{gui_version}-{label}-{arch}{extension}'
    if system == 'darwin':
        subprocess.run(['ditto','-c','-k','--sequesterRsrc','--keepParent',str(bundle),str(archive)],check=True)
    elif system == 'linux':
        with tarfile.open(archive, 'w:gz', dereference=False) as stream:
            stream.add(bundle, arcname=bundle.name)
    else:
        shutil.make_archive(str(archive.with_suffix('')), 'zip', bundle.parent, bundle.name)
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
    args=parser.parse_args()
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
    out.mkdir(parents=True,exist_ok=True)
    signature={'status':'NOT RUN'}
    if mac:
        subprocess.run(['codesign','--verify','--deep','--strict','--verbose=2',str(bundle)],check=True)
        info=subprocess.run(['codesign','-dv','--verbose=4',str(bundle)],capture_output=True,text=True,check=True)
        signature={'status':'PASS','scope':'Development code signature only, not Developer ID/notarization','details':info.stderr}
        arches=subprocess.check_output(['lipo','-archs',str(executable)],text=True).strip().split()
        if arches!=[args.arch]:raise RuntimeError(f'Unexpected binary architecture: {arches}')
        if not os.access(executable,os.X_OK):raise RuntimeError('App executable lacks executable permission.')
    startup=probe(executable,contract) if args.probe else {'status':'NOT RUN'}
    gui_version=tomllib.loads((root/'gui/pyproject.toml').read_text())['project']['version']
    archive=None if args.reports_only else archive_bundle(bundle,out,gui_version,args.arch,sys.platform)
    from PyQt6.QtCore import QT_VERSION_STR,PYQT_VERSION_STR,qVersion
    manifest={'commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip(),
        'os':platform.platform(),'architecture':args.arch,'python':sys.version,'pyinstaller':version('pyinstaller'),
        'qt':QT_VERSION_STR,'qt_runtime':qVersion(),'pyqt':PYQT_VERSION_STR,'dependencies':sorted(f"{d.metadata['Name']}=={d.version}" for d in distributions()),
        'source_dirty':bool(subprocess.check_output(['git','status','--porcelain','--untracked-files=normal'],cwd=root,text=True).strip()),
        'dependency_locks':{p.name:sha(p) for p in (root/'gui/packaging').glob('requirements-*.lock')},
        'packaging_inputs':{p.name:sha(p) for p in (root/'gui/packaging').iterdir() if p.suffix in ('.py','.spec','.ps1')},
        'gui_version':gui_version,'legal_notice_integrity':'PASS','distribution_approval':legal['distribution_approval'],
        'contract_sha256':sha(root/'backend_contract.json'),'backend':contract['backend'],'image':contract['docker']['image'],
        'artifact':archive.name if archive else None,'artifact_sha256':sha(archive) if archive else None,'resources':{k:str(p.relative_to(bundle)) for k,p in located.items()},
        'build':{'status':'PASS'},'frozen_startup':startup,'signature':signature,
        'Docker_integration':{'status':'NOT RUN'},'end_to_end':{'status':'NOT RUN'}}
    write_release_reports(bundle,out,manifest,legal)
    if archive is not None:
        (out/(archive.name+'.manifest.json')).write_text(json.dumps(manifest,indent=2)+'\n')
        (out/(archive.name+'.sha256')).write_text(sha(archive)+'  '+archive.name+'\n')


if __name__=='__main__':main()
