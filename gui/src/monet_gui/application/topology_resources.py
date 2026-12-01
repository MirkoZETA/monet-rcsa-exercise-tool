"""Bounded, Qt-free extraction from an installed immutable Docker image."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile
from threading import Lock
import uuid

from monet_gui.contract_storage import active_contract_path
from monet_gui.application.topology import TopologyError, load_topology_resource

MAX_BYTES = 2 * 1024 * 1024


class TopologyPending(TopologyError):
    """A resource requires asynchronous local Docker extraction."""


class TextResource:
    def __init__(self, raw):
        self.raw = raw

    def read_text(self, encoding='utf-8'):
        return self.raw


class DockerTopologyResources:
    def __init__(self, image, *, cache_root=None):
        if re.fullmatch(r'.+@sha256:[a-f0-9]{64}', image) is None:
            raise TopologyError('Topology extraction requires a digest-pinned image.')
        self.image = image
        self.root = (Path(cache_root) if cache_root is not None else
                     active_contract_path().parent.parent / 'topologies')
        if not self.root.is_absolute():
            raise TopologyError('Topology cache must be absolute.')
        self.root = self.root / hashlib.sha256(image.encode()).hexdigest()
        self._inspection = None
        self._lock = Lock()

    def _key(self, entry):
        path = PurePosixPath(entry.backend_path)
        if (entry.format != 'monet-topology/1' or path.is_absolute()
                or '..' in path.parts or '\\' in entry.backend_path
                or path.parts[:2] != ('resources', 'topologies') or path.suffix != '.json'):
            raise TopologyError('Unsupported topology format or unsafe resource path.')
        return hashlib.sha256(json.dumps([entry.id, entry.token, str(path)]).encode()).hexdigest()

    def _cache_path(self, entry):
        return self.root / (self._key(entry) + '.json')

    def local(self, entry):
        path = self._cache_path(entry)
        try:
            if path.is_symlink() or path.stat().st_size > MAX_BYTES * 2:
                raise ValueError('oversize cache')
            data = json.loads(path.read_text(encoding='utf-8'))
            raw = data['raw']
            if (data['image'] != self.image or data['id'] != entry.id
                    or data['path'] != entry.backend_path
                    or not re.fullmatch(r'sha256:[a-f0-9]{64}', data['image_id'])
                    or len(raw.encode()) > MAX_BYTES
                    or hashlib.sha256(raw.encode()).hexdigest() != data['sha256']):
                raise ValueError('cache provenance mismatch')
            resource = TextResource(raw)
            load_topology_resource(resource, entry.token)
            return resource
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            pass  # Corrupt entries are replaced only after successful extraction.
        raise TopologyPending(f'Topology {entry.id}: resource is not available locally; prepare the pinned image or retry.')

    def _docker(self, *args):
        try:
            result = subprocess.run(['docker', *args], capture_output=True, text=True,
                                    timeout=30, check=True)
            return result.stdout.strip()
        except (OSError, subprocess.SubprocessError) as error:
            raise TopologyError(f'Docker topology resource operation failed: {error}') from error

    def obtain(self, entry):
        with self._lock:
            try:
                return self.local(entry)
            except TopologyPending:
                pass
            if self._inspection is None:
                info = json.loads(self._docker('image', 'inspect', self.image))[0]
                image_id, directory = info['Id'], info['Config']['WorkingDir']
                if (re.fullmatch(r'sha256:[a-f0-9]{64}', image_id) is None
                        or not directory.startswith('/') or '..' in PurePosixPath(directory).parts):
                    raise TopologyError('Invalid Docker image identity or working directory.')
                self._inspection = (image_id, directory)
            image_id, directory = self._inspection
            container = 'monet-topology-' + uuid.uuid4().hex
            # Use our own name even if create times out after the daemon creates it.
            try:
                self._docker('create', '--pull=never', '--name', container, image_id)
                with tempfile.TemporaryDirectory(prefix='monet-topology-') as tmp:
                    path = Path(tmp) / 'topology.json'
                    self._docker('cp', container + ':' + str(PurePosixPath(directory) / entry.backend_path), str(path))
                    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
                        raise TopologyError('Topology resource is not a bounded regular JSON file.')
                    raw = path.read_text(encoding='utf-8')
                    load_topology_resource(TextResource(raw), entry.token)
                    data = dict(image=self.image, image_id=image_id, id=entry.id,
                                path=entry.backend_path, raw=raw,
                                sha256=hashlib.sha256(raw.encode()).hexdigest())
                    self.root.mkdir(parents=True, exist_ok=True)
                    temporary = None
                    try:
                        with tempfile.NamedTemporaryFile(dir=self.root, delete=False) as f:
                            temporary = Path(f.name)
                            f.write(json.dumps(data, ensure_ascii=False).encode())
                        os.replace(temporary, self._cache_path(entry))
                    finally:
                        if temporary is not None:
                            temporary.unlink(missing_ok=True)
                    return TextResource(raw)
            finally:
                self._docker('rm', '-f', container)
