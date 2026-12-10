"""Bounded, Qt-free extraction from an installed immutable Docker image."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tempfile
from threading import Lock
import uuid

from monet_gui.contract_storage import active_contract_path
from monet_gui.application.topology import TopologyError, load_topology_resource

MAX_BYTES = 2 * 1024 * 1024
OWNER_LABEL = 'org.monet-gui.topology'


@contextmanager
def _preserve_primary_error(cleanup, description):
    primary = None
    try:
        yield
    except BaseException as error:
        primary = error
        raise
    finally:
        try:
            cleanup()
        except (OSError, TopologyError) as error:
            message = f'{description}: {error}'
            if primary is None:
                raise TopologyError(message) from error
            if isinstance(primary, Exception):
                raise TopologyError(f'{primary} | {message}') from primary
            primary.add_note(message)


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

    def _docker(self, *args, env=None):
        # A windowed Windows build has no console for docker.exe to inherit.
        windows_options = {'creationflags': subprocess.CREATE_NO_WINDOW} if sys.platform == 'win32' else {}
        try:
            result = subprocess.run(['docker', *args], capture_output=True, text=True,
                                    timeout=30, check=True, env=env, **windows_options)
            return result.stdout.strip()
        except (OSError, subprocess.SubprocessError) as error:
            diagnostic = getattr(error, 'stderr', None)
            if isinstance(diagnostic, bytes):
                diagnostic = diagnostic.decode(errors='replace')
            detail = f'{error} | {diagnostic.strip()}' if diagnostic and diagnostic.strip() else str(error)
            raise TopologyError(f'Docker topology resource operation failed: {detail}') from error

    def _endpoint_options(self, env):
        context = env.get('DOCKER_CONTEXT')
        host = env.get('DOCKER_HOST')
        if host and not context:
            return ('--host', host)
        if not context:
            try:
                context = self._docker('context', 'show', env=env)
            except TopologyError as error:
                raise TopologyError(f'Could not resolve Docker context: {error}') from error
        if not context or any(character.isspace() for character in context):
            raise TopologyError('Could not resolve Docker context: empty or invalid context name.')
        return ('--context', context)

    def _remove_owned_container(self, docker, name, container_id):
        if container_id is None:
            # A timed-out create can leave a stopped container. Resolve only the
            # unique label assigned to this operation, never a container by name.
            output = docker('container', 'ls', '--all', '--no-trunc', '--format', '{{.ID}}',
                            '--filter', f'label={OWNER_LABEL}={name}')
            if not output:
                raise TopologyError(f'Cleanup could not be confirmed for {name}: no owned container found.')
            if not re.fullmatch(r'[0-9a-f]{64}', output):
                raise TopologyError(f'Cleanup could not be confirmed for {name}: ownership is ambiguous.')
            container_id = output
        try:
            # The extraction container never runs and has no user mounts.
            docker('rm', '-f', '--volumes', container_id)
        except TopologyError as error:
            stderr = getattr(error.__cause__, 'stderr', '') or ''
            if not isinstance(stderr, str) or not any(
                line.casefold().endswith(f'no such container: {container_id}') for line in stderr.splitlines()
            ):
                raise

    def obtain(self, entry):
        with self._lock:
            try:
                return self.local(entry)
            except TopologyPending:
                pass
            env = os.environ.copy()
            options = self._endpoint_options(env)
            # A named context stays selected across CLI calls. Its definition and
            # the daemon it refers to must remain stable during the operation.
            def docker(*args):
                return self._docker(*options, *args, env=env)

            config = env.get('DOCKER_CONFIG') or Path.home() / '.docker'
            endpoint = (options, Path(config).absolute(), env.get('DOCKER_HOST'),
                        env.get('DOCKER_TLS'), env.get('DOCKER_TLS_VERIFY'), env.get('DOCKER_CERT_PATH'))
            if self._inspection is None or self._inspection[0] != endpoint:
                info = json.loads(docker('image', 'inspect', self.image))[0]
                image_id, directory = info['Id'], info['Config']['WorkingDir']
                if (re.fullmatch(r'sha256:[a-f0-9]{64}', image_id) is None
                        or not directory.startswith('/') or '..' in PurePosixPath(directory).parts):
                    raise TopologyError('Invalid Docker image identity or working directory.')
                self._inspection = (endpoint, image_id, directory)
            _, image_id, directory = self._inspection
            container = 'monet-topology-' + uuid.uuid4().hex
            container_id = None
            with _preserve_primary_error(lambda: self._remove_owned_container(docker, container, container_id),
                                         'Topology container cleanup failed'):
                output = docker('create', '--pull=never', '--name', container,
                                '--label', f'{OWNER_LABEL}={container}', image_id)
                if not re.fullmatch(r'[0-9a-f]{64}', output):
                    raise TopologyError('Docker topology container creation returned no valid container ID.')
                container_id = output
                temporary_dir = tempfile.TemporaryDirectory(prefix='monet-topology-')
                with _preserve_primary_error(temporary_dir.cleanup, 'Topology temporary directory cleanup failed'):
                    path = Path(temporary_dir.name) / 'topology.json'
                    docker('cp', container_id + ':' + str(PurePosixPath(directory) / entry.backend_path), str(path))
                    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
                        raise TopologyError('Topology resource is not a bounded regular JSON file.')
                    raw = path.read_text(encoding='utf-8')
                    load_topology_resource(TextResource(raw), entry.token)
                    data = dict(image=self.image, image_id=image_id, id=entry.id,
                                path=entry.backend_path, raw=raw,
                                sha256=hashlib.sha256(raw.encode()).hexdigest())
                    self.root.mkdir(parents=True, exist_ok=True)
                    temporary = None

                    def remove_temporary_file():
                        if temporary is not None:
                            temporary.unlink(missing_ok=True)

                    with _preserve_primary_error(remove_temporary_file, 'Topology temporary file cleanup failed'):
                        with tempfile.NamedTemporaryFile(dir=self.root, delete=False) as f:
                            temporary = Path(f.name)
                            f.write(json.dumps(data, ensure_ascii=False).encode())
                        os.replace(temporary, self._cache_path(entry))
            return TextResource(raw)
