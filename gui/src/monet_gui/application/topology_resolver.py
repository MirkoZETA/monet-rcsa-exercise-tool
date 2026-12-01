"""Contract catalog and immutable graph cache, independent of Qt."""
from dataclasses import dataclass
import json
from pathlib import Path, PurePosixPath

from monet_gui.backend_contract import parse_contract
from monet_gui.application.topology import TopologyError, load_topology_resource
from monet_gui.application.topology_resources import TopologyPending


@dataclass(frozen=True)
class TopologyResource:
    id: str
    token: str
    label: str
    backend_path: str
    format: str


class TopologyResolver:
    """One validated active catalog and graph cache; extraction is explicit.

    asset_root, when supplied, contains the contract-relative resources/ tree.
    Digest-pinned contracts use validated local caches, with explicit
    allow_extract for a worker to obtain missing assets. New compatible entries
    need assets plus metadata, not an ID switch statement or a new graph model.
    """
    def __init__(self, contract, *, asset_root=None, resources=None):
        try:
            validated = parse_contract(json.dumps(contract.data).encode())
        except (ValueError, TypeError, RecursionError) as error:
            raise TopologyError(f'Invalid topology contract: {error}') from error
        parameters = [p for p in validated.parameters if p.get('resource_ref') == 'topologies']
        if len(parameters) != 1:
            raise TopologyError('Topology catalog requires exactly one topology choice parameter.')
        parameter = parameters[0]
        self.parameter_id = parameter['id']
        choices = {c['id']: c for c in parameter['choices']}
        self.entries = tuple(TopologyResource(r['id'], choices[r['id']]['token'],
                             choices[r['id']]['label'], r['backend_path'], r['format'])
                             for r in validated.topologies)
        self._by_id = {entry.id: entry for entry in self.entries}
        self._by_token = {entry.token: entry for entry in self.entries}
        if asset_root is None:
            self._root = None
        else:
            root = Path(asset_root)
            if not root.is_absolute():
                raise TopologyError('Topology asset root must be absolute.')
            self._root = root.resolve()
        self.resources = resources
        if resources is None and asset_root is None and '@sha256:' in validated.docker_image:
            from monet_gui.application.topology_resources import DockerTopologyResources
            self.resources = DockerTopologyResources(validated.docker_image)
        self._cache = {}

    def definition(self, topology_id):
        if not isinstance(topology_id, str) or topology_id not in self._by_id:
            raise TopologyError(f'Topology ID {topology_id!r} is unavailable under the active contract.')
        return self._by_id[topology_id]

    def from_token(self, token):
        if not isinstance(token, str) or token not in self._by_token:
            raise TopologyError(f'Topology CLI token {token!r} is unavailable under the active contract.')
        return self._by_token[token]

    def load(self, topology_id, *, allow_extract=False):
        entry = self.definition(topology_id)
        if topology_id not in self._cache:
            resource = (self._root.joinpath(*PurePosixPath(entry.backend_path).parts)
                        if self._root is not None else None)
            if isinstance(resource, Path) and not resource.resolve().is_relative_to(self._root.resolve()):
                raise TopologyError(f'Topology {entry.id}: resource escapes the local asset root.')
            try:
                if self.resources is not None:
                    resource = (self.resources.obtain(entry) if allow_extract else self.resources.local(entry))
                if resource is None:
                    raise TopologyError('Topology extraction requires a digest-pinned image.')
                topology = load_topology_resource(resource, entry.token)
            except TopologyPending:
                raise
            except (TopologyError, OSError, RecursionError) as error:
                raise TopologyError(f'Topology {entry.id} ({entry.token}), asset {entry.backend_path}: {error}') from error
            self._cache[topology_id] = topology
        return self._cache[topology_id]

    def clear_cache(self):
        self._cache.clear()

    def id_for_run(self, run):
        """Resolve existing metadata under this catalog; reject conflicting identities.

        Stable IDs come from parameter_selections/contract_provenance; parameters
        contains serialized CLI tokens. Display names, run IDs, algorithm choices
        and contract revision hashes are not topology identity.
        """
        metadata = run.metadata
        if not isinstance(metadata, dict):
            raise TopologyError('Saved run has invalid topology metadata.')
        candidates = []
        for name in ('parameter_selections', 'parameters'):
            data = metadata.get(name, {})
            if not isinstance(data, dict):
                raise TopologyError(f'Saved run {name} is not a parameter record.')
            if self.parameter_id in data:
                entry = (self.from_token(data[self.parameter_id]) if name == 'parameters'
                         else self.definition(data[self.parameter_id]))
                candidates.append(entry.id)
        provenance = metadata.get('contract_provenance', {})
        if not isinstance(provenance, dict) or not isinstance(provenance.get('topologies', {}), dict):
            raise TopologyError('Saved run has invalid topology provenance.')
        if self.parameter_id in provenance.get('topologies', {}):
            candidates.append(self.definition(provenance['topologies'][self.parameter_id]).id)
        if not candidates:
            raise TopologyError('Saved run has no recorded topology identity.')
        if len(set(candidates)) != 1:
            raise TopologyError('Saved run has conflicting topology IDs and CLI tokens.')
        return candidates[0]

    def load_for_run(self, run):
        return self.load(self.id_for_run(run))
