"""Collect legal texts for dependencies selected by PyInstaller.

The build-time inventory ties notices to package and file identities.
Review the applicable source delivery and replacement requirements separately.
"""
import hashlib
from importlib import metadata
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import sysconfig


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def normalized(name):
    return re.sub(r'[-_.]+', '-', name).lower()


def notice_file(path):
    name = Path(str(path)).name.lower()
    return ('/licenses/' in str(path).lower() or
            ('/mpl-data/fonts/' in str(path).lower() and name.startswith('readme')) or
            name.startswith(('license', 'copying', 'copyright', 'notice', 'authors')))


def collect_notice_datas(root, analysis, output):
    root, output = Path(root), Path(output) / 'distribution-notices'
    output.mkdir(parents=True, exist_ok=True)
    datas, texts = {}, []

    def add(source, destination):
        source = Path(source)
        target = PurePosixPath(destination)
        if target.is_absolute() or '..' in target.parts:
            raise ValueError('Unsafe notice destination')
        if not source.is_file():
            raise ValueError(f'Required notice is absent: {destination}')
        if destination in datas and digest(datas[destination]) != digest(source):
            raise ValueError(f'Conflicting notice: {destination}')
        datas[destination] = source
        return destination

    for relative in ('LICENSE', 'LICENSING.md', 'THIRD_PARTY_NOTICES.md',
                     'packaging/rebuild-and-replace.md', 'packaging/source-index.json'):
        add(root / 'gui' / relative, 'legal/gui/' + relative)
    records = [row for attr in ('pure', 'binaries', 'scripts')
               for row in getattr(analysis, attr, ()) if len(row) == 3]
    used = {Path(row[1]).resolve() for row in records if Path(row[1]).is_file()}
    owners, components, uncollected = {}, [], []
    for dist in metadata.distributions():
        name = dist.metadata.get('Name', '')
        if not name:
            continue
        files = dist.files or ()
        matched = [Path(dist.locate_file(f)).resolve() for f in files
                   if Path(dist.locate_file(f)).resolve() in used]
        if not matched:
            uncollected.append({'name': name, 'version': dist.version})
            continue
        key = normalized(name)
        for path in matched:
            owners[path] = key
        notices = []
        for f in files:
            if not notice_file(f) or not Path(dist.locate_file(f)).is_file():
                continue
            relative = PurePosixPath(str(f).replace('\\', '/'))
            if relative.is_absolute() or '..' in relative.parts:
                relative = PurePosixPath('external-' + digest(dist.locate_file(f))[:12] + '-' + relative.name)
            notices.append(add(dist.locate_file(f), f'legal/third-party/{key}/{relative}'))
        components.append({'name': name, 'version': dist.version,
                           'license_expression': dist.metadata.get('License-Expression'),
                           'license_metadata': dist.metadata.get('License') or None,
                           'evidence': 'Files present in PyInstaller analysis',
                           'notices': sorted(set(notices)),
                           'review': 'Review original texts and source/replacement obligations' if notices
                                     else 'Missing original notice texts: identify and review before distribution'})

    python_notices = []
    # CPython license/acknowledgements plus any interpreter-distributor notice.
    for source, destination in (
        (Path(sysconfig.get_path('stdlib')) / 'LICENSE.txt', 'legal/third-party/cpython/LICENSE.txt'),
        (Path(sys.base_prefix) / 'LICENSE.txt', 'legal/third-party/python-distribution/LICENSE.txt'),
    ):
        if source.is_file():
            python_notices.append(add(source, destination))
    # Ubuntu build hosts expose copyright and license terms for collected OS libs.
    native_rows = [row for row in getattr(analysis, 'binaries', ()) if Path(row[1]).is_file()]
    system_paths = {str(Path(row[1]).resolve()) for row in native_rows
                    if Path(row[1]).resolve() not in owners and
                    str(Path(row[1]).resolve()).startswith(('/usr/lib/', '/lib/'))}
    system_owners = {}
    if sys.platform == 'linux' and system_paths and shutil.which('dpkg-query'):
        result = subprocess.run(['dpkg-query', '--search', *sorted(system_paths)],
                                capture_output=True, text=True, timeout=10)
        for line in result.stdout.splitlines():
            if ': ' not in line:
                continue
            packages, path = line.split(': ', 1)
            if path in system_paths:
                system_owners[path] = packages.split(', ')[0]
    system_notices = {}
    for package in sorted(set(system_owners.values())):
        source = Path('/usr/share/doc') / package.split(':')[0] / 'copyright'
        if source.is_file():
            system_notices[package] = add(source, 'legal/system/' + package.replace(':', '-') + '/copyright')
            for name in set(re.findall(r'/usr/share/common-licenses/([A-Za-z0-9.+-]+)', source.read_text(errors='replace'))):
                common = Path('/usr/share/common-licenses') / name
                if common.is_file():
                    add(common, 'legal/system/common-licenses/' + name)
    system_versions = {}
    system_sources = {}
    if system_owners:
        result = subprocess.run(['dpkg-query', '--show', '--showformat=${binary:Package}\t${Version}\t${source:Package}\t${source:Version}\n',
                                 *sorted(set(system_owners.values()))],
                                capture_output=True, text=True, timeout=10, check=True)
        for line in result.stdout.splitlines():
            fields = line.split('\t')
            if len(fields) >= 2:
                system_versions[fields[0]] = fields[1]
            if len(fields) == 4:
                system_sources[fields[0]] = {'package': fields[2], 'version': fields[3]}

    component_versions = {normalized(c['name']): c['version'] for c in components}
    native = []
    stdlib = Path(sysconfig.get_path('stdlib')).resolve()
    for destination, source, kind in native_rows:
        path = Path(source).resolve()
        package = owners.get(path) or system_owners.get(str(path))
        if not package and (path.is_relative_to(stdlib/'lib-dynload') or
                            (path.parent == Path(sys.base_prefix).resolve()/'DLLs' and path.suffix == '.pyd') or
                            ((path.name.startswith('libpython'+str(sys.version_info.major)+'.'+str(sys.version_info.minor)) or
                              path.name.lower() == f'python{sys.version_info.major}{sys.version_info.minor}.dll') and
                             path.is_relative_to(Path(sys.base_prefix).resolve()))):
            package = 'cpython'
        native.append({'path': destination.replace('\\', '/'), 'sha256': digest(path),
                       'package': package,
                       'package_version': (sys.version.split()[0] if package == 'cpython' else
                                           component_versions.get(package) or system_versions.get(package)),
                       'system_notice': system_notices.get(package),
                       'review': 'Package provenance recorded. Consult the matching notices, source and replacement materials' if package
                                 else 'Unattributed native library: identify terms before distribution'})
    for destination, source in sorted(datas.items()):
        texts.append({'path': destination, 'sha256': digest(source)})
    inventory = {
        'format': 'monet-distribution-notices/1',
        'distribution_scope': 'Inventory of collected components and available notices. Use the release-specific corresponding source and replacement materials. Distribution requirements depend on the actual payload.',
        'components': sorted(components, key=lambda c: normalized(c['name'])),
        'python': {'version': sys.version.split()[0], 'notices': python_notices},
        'native_libraries': sorted(native, key=lambda c: c['path']),
        'system_package_versions': system_versions,
        'system_source_packages': system_sources,
        'installed_but_not_selected': sorted(uncollected, key=lambda c: normalized(c['name'])),
        'files': texts,
    }
    path = output / 'manifest.json'
    path.write_text(json.dumps(inventory, indent=2) + '\n', encoding='utf-8')
    datas['legal/manifest.json'] = path
    return [(destination, str(source), 'DATA') for destination, source in sorted(datas.items())]
