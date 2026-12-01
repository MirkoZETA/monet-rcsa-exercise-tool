"""Read-only MONet topology data, independent of Qt and simulation results."""

import json
import math
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Mapping


class TopologyError(ValueError):
    """The topology cannot be read or has invalid essential fields."""


@dataclass(frozen=True)
class Node:
    id: int
    label: str
    latitude: float
    longitude: float
    attributes: Mapping[str, object]


@dataclass(frozen=True)
class DirectedLink:
    id: int
    source_id: int
    destination_id: int
    length_km: float
    attributes: Mapping[str, object]


@dataclass(frozen=True)
class PhysicalConnection:
    """An endpoint bundle for drawing, retaining every directional/parallel ID.

    This does not assert that the records describe a single physical cable.
    No reverse IDs or directional metrics are inferred.
    """

    node_ids: tuple[int, int]
    directed_link_ids: tuple[int, ...]


@dataclass(frozen=True)
class Topology:
    identifier: str
    name: str
    nodes: Mapping[int, Node]
    links: Mapping[int, DirectedLink]
    physical_connections: tuple[PhysicalConnection, ...]
    attributes: Mapping[str, object]


def _freeze(value):
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    return value


def _identifier(value, context):
    if type(value) is not int or value < 0:
        raise TopologyError(f"{context} must be a nonnegative integer")
    return value


def _number(value, context, minimum, maximum=math.inf):
    if (type(value) not in (int, float) or not math.isfinite(value)
            or not minimum <= value <= maximum):
        raise TopologyError(f"{context} must be finite and in [{minimum}, {maximum}]")
    return value


def _text(value, context):
    if not isinstance(value, str) or not value.strip():
        raise TopologyError(f"{context} must be a nonempty string")
    return value


def _load(resource, identifier):
    try:
        data = json.loads(resource.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as error:
        raise TopologyError(f"Cannot read topology {identifier}: {error}") from error
    if not isinstance(data, dict):
        raise TopologyError("Topology must be a JSON object")
    name = _text(data.get("name"), "Topology name")
    for key in ("nodes", "links"):
        if not isinstance(data.get(key), list) or not data[key]:
            raise TopologyError(f"Topology {key} must be a nonempty array")
    attributes = _freeze(data)
    nodes = {}
    for raw in attributes["nodes"]:
        if not isinstance(raw, Mapping):
            raise TopologyError("Each node must be an object")
        node_id = _identifier(raw.get("id"), "Node ID")
        if node_id in nodes:
            raise TopologyError(f"Duplicate node ID {node_id}")
        nodes[node_id] = Node(
            node_id, _text(raw.get("label"), f"Node {node_id} label"),
            _number(raw.get("latitude"), f"Node {node_id} latitude", -90, 90),
            _number(raw.get("longitude"), f"Node {node_id} longitude", -180, 180), raw,
        )
    links = {}
    groups = {}
    for raw in attributes["links"]:
        if not isinstance(raw, Mapping):
            raise TopologyError("Each link must be an object")
        link_id = _identifier(raw.get("id"), "Link ID")
        if link_id in links:
            raise TopologyError(f"Duplicate link ID {link_id}")
        source = _identifier(raw.get("src"), f"Link {link_id} source")
        destination = _identifier(raw.get("dst"), f"Link {link_id} destination")
        if source not in nodes or destination not in nodes:
            raise TopologyError(f"Link {link_id} references an unknown node")
        links[link_id] = DirectedLink(
            link_id, source, destination,
            _number(raw.get("length"), f"Link {link_id} length", 0), raw,
        )
        endpoints = tuple(sorted((source, destination)))
        groups.setdefault(endpoints, []).append(link_id)
    connections = tuple(PhysicalConnection(pair, tuple(ids)) for pair, ids in groups.items())
    return Topology(identifier, name, MappingProxyType(nodes), MappingProxyType(links),
                    connections, attributes)


def load_topology(path: str | Path) -> Topology:
    """Load an explicit MONet JSON path; retain all original attributes."""
    path = Path(path)
    return _load(path, path.stem)


def load_topology_resource(resource, identifier: str) -> Topology:
    """Read a package Traversable or Path using the same essential-field parser."""
    return _load(resource, identifier)
