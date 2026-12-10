"""One Qt-free, versioned contract validator and normalized capability model."""

import json
import re
import sys
from copy import deepcopy
from hashlib import sha256
from dataclasses import dataclass
from pathlib import Path, PurePosixPath


class ContractError(ValueError):
    """The contract could not be read or contains an invalid definition."""


class UnsupportedSchemaError(ContractError):
    """A well-formed document declares a contract language this GUI cannot use."""


@dataclass(frozen=True)
class BackendContract:
    data: dict

    @property
    def schema_version(self): return self.data['schema_version']

    @property
    def revision(self):
        return sha256(json.dumps(self.data,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()

    @property
    def topologies(self): return tuple(deepcopy(self.data['resources']['topologies']))

    @property
    def docker_image(self) -> str:
        return validate_docker_image(self.data["docker"]["image"])

    @property
    def parameters(self) -> list[dict]:
        return self.data["parameters"]

    def topology_parameter(self) -> dict:
        """Return the validated choice binding needed to initialize Network."""
        bindings = [p for p in self.parameters if p.get("resource_ref") == "topologies"]
        if len(bindings) != 1:
            raise ContractError("The GUI requires exactly one topology choice parameter.")
        parameter = bindings[0]
        if not any(choice["id"] == parameter.get("default") for choice in parameter["choices"]):
            raise ContractError(f"Topology choice parameter {parameter['id']!r} requires a valid default.")
        return parameter

    @property
    def defaults(self) -> dict:
        """GUI-facing defaults; application-managed runtime paths are excluded."""
        return {
            parameter["id"]: parameter["default"]
            for parameter in self.parameters
            if parameter["type"] != "runtime_path" and "default" in parameter
        }

    def choices(self, parameter_id: str) -> list[dict]:
        """Return choice definitions (id, label, token), without token conversion.

        Raise KeyError for an unknown parameter, ValueError for a non-choice.
        """
        for parameter in self.parameters:
            if parameter["id"] == parameter_id:
                if parameter["type"] != "choice":
                    raise ValueError(f"Parameter {parameter_id!r} is not a choice.")
                return parameter["choices"]
        raise KeyError(parameter_id)

    @property
    def outputs(self) -> list[dict]:
        return self.data["outputs"]

    @property
    def plots(self) -> list[dict]:
        return self.data["plots"]


def local_contract_path() -> Path:
    """Locate the unchanged source or bundled contract, never relative to cwd."""
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "backend_contract.json"
    return Path(__file__).resolve().parents[3] / "backend_contract.json"


def local_schema_path() -> Path:
    return local_contract_path().with_name("backend_contract.schema.json")


def validate_docker_image(image: object) -> str:
    """Accept conventional registry/repository[:tag][@sha256:digest] references.

    URLs, options, whitespace, shell syntax, and bare image IDs are not image
    references. IPv6 registries and digest algorithms other than SHA256 are not
    supported by this small validator.
    """
    component = r"[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*"
    registry = r"(?:[a-z0-9]+(?:[.-][a-z0-9]+)*(?::[0-9]+)?/)?"
    pattern = (registry + component + rf"(?:/{component})*"
               + r"(?::[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})?"
               + r"(?:@sha256:[a-f0-9]{64})?")
    if (not isinstance(image, str) or len(image) > 512
            or re.fullmatch(pattern, image) is None
            or re.fullmatch(r"sha256:[a-f0-9]{64}", image)):
        raise ContractError("docker.image must be a valid Docker image reference.")
    return image


def load_contract(path: str | Path, *, require_topology: bool = False) -> BackendContract:
    """Read UTF-8 JSON from an explicit absolute path and validate it.

    No default location or current-working-directory lookup is used. Reading,
    JSON syntax, and definition errors all raise ContractError with context.
    """
    path = Path(path)
    if not path.is_absolute():
        raise ContractError("Contract path must be absolute.")
    try:
        with path.open("rb") as stream:
            raw = stream.read(1024 * 1024 + 1)
    except OSError as error:
        raise ContractError(f"Cannot load contract {path}: {error}") from error
    return parse_contract(raw, source=str(path), require_topology=require_topology)


def parse_contract(raw: bytes, *, source='contract bytes', require_topology: bool = False) -> BackendContract:
    """Parse local or remote bytes. Installed GUI contracts require a topology binding."""
    try:
        if len(raw) > 1024 * 1024:
            raise ContractError("Contract exceeds 1 MiB.")
        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result: raise ContractError(f"Duplicate JSON key: {key}")
                result[key] = value
            return result
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                          parse_constant=lambda value: (_ for _ in ()).throw(ContractError("Nonfinite JSON value")))
    except ContractError:
        raise
    except (ValueError, RecursionError) as error:
        raise ContractError(f"Cannot load contract {source}: {error}") from error

    try:
        _validate(data)
        contract = BackendContract(deepcopy(data))
        if require_topology:
            contract.topology_parameter()
    except UnsupportedSchemaError:
        raise
    except (ContractError, ValueError, TypeError) as error:
        raise ContractError(f"Invalid contract {source}: {error}") from error
    return contract


def _text(definition: dict, field: str, location: str) -> str:
    value = definition.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ContractError(f"{location}.{field} must be a non-empty string.")
    return value


def _definitions(parent: dict, field: str, location: str) -> list[dict]:
    definitions = parent.get(field)
    if not isinstance(definitions, list):
        raise ContractError(f"{location}.{field} must be an array.")
    identifiers = set()
    for index, definition in enumerate(definitions):
        item_location = f"{location}.{field}[{index}]"
        if not isinstance(definition, dict):
            raise ContractError(f"{item_location} must be an object.")
        identifier = _text(definition, "id", item_location)
        if identifier in identifiers:
            raise ContractError(f"Duplicate id {identifier!r} in {location}.{field}.")
        identifiers.add(identifier)
    return definitions


def _validate_parameter(parameter: dict) -> None:
    location = f"parameter {parameter['id']!r}"
    for field in ("label", "description", "type"):
        _text(parameter, field, location)
    kind = parameter["type"]
    if kind not in ("choice", "integer", "boolean", "string", "runtime_path"):
        raise ContractError(f"{location}: unsupported type {kind!r}.")
    for field in ("visible", "editable"):
        if field in parameter and type(parameter[field]) is not bool:
            raise ContractError(f"{location}.{field} must be a boolean.")

    allowed = {'id','label','description','type','position','option','option_style','required','default',
               'choices','minimum','maximum','min_length','max_length','true_token','false_token',
               'resource_ref','visible','editable'}
    if set(parameter) - allowed: raise ContractError(f"{location}: unsupported parameter fields")
    common={'id','label','description','type','position','option','option_style','required','default','visible','editable'}
    specific={'choice':{'choices','resource_ref'},'integer':{'minimum','maximum'},'boolean':{'true_token','false_token'},'string':{'min_length','max_length'},'runtime_path':set()}
    if set(parameter)-(common|specific[kind]): raise ContractError(f'{location}: unsupported fields for type')
    if 'option_style' in parameter and 'option' not in parameter: raise ContractError('Option style requires an option')
    if 'required' in parameter and type(parameter['required']) is not bool:
        raise ContractError(f"{location}.required must be boolean")
    if 'option' in parameter:
        if 'position' in parameter or re.fullmatch(r'--[a-z][a-z0-9-]*',parameter['option']) is None:
            raise ContractError(f"{location}: invalid option binding")
        if parameter.get('option_style','separate') not in ('separate','equals'):
            raise ContractError(f"{location}: unsupported option style")
    elif not parameter.get('required',True):
        raise ContractError(f"{location}: positional parameters must be required")
    if kind == "choice":
        choices = _definitions(parameter, "choices", location)
        if not choices:
            raise ContractError(f"{location}.choices must not be empty.")
        tokens = set()
        for choice in choices:
            if set(choice)-{"id","label","token","description"}: raise ContractError("Unsupported choice fields")
            _text(choice, "label", location + ".choices")
            token = _text(choice, "token", location + ".choices")
            if any(ord(c)<32 for c in token): raise ContractError(f"{location}: token must not contain NUL or control characters")
            if token in tokens:
                raise ContractError(f"{location}: duplicate backend token {token!r}.")
            tokens.add(token)
        default = parameter.get("default")
        if "default" in parameter and default not in {choice["id"] for choice in choices}:
            raise ContractError(f"{location}.default must name a choice id.")

    elif kind == "integer":
        if any(type(parameter[x]) is int and not -2**31<=parameter[x]<=2**31-1 for x in ('minimum','maximum','default') if x in parameter):
            raise ContractError("Parameter exceeds QSpinBox's integer range")
        for field in ("minimum", "maximum", "default"):
            if field in parameter:
                # bool is an int subclass, but never an integer CLI setting.
                if type(parameter.get(field)) is not int:
                    raise ContractError(f"{location}.{field} must be an integer.")
        minimum, maximum = parameter.get("minimum"), parameter.get("maximum")
        if minimum is not None and maximum is not None and minimum > maximum:
            raise ContractError(f"{location}: minimum must not exceed maximum.")
        default = parameter.get("default")
        if default is not None and ((minimum is not None and default < minimum)
                or (maximum is not None and default > maximum)):
            raise ContractError(f"{location}.default is outside its integer constraints.")

    elif kind in ('string','boolean'):
        from monet_gui.application.simulation_config import parameter_argument
        if kind == 'boolean':
            for key in ('true_token','false_token'):
                token=_text(parameter,key,location)
                if any(ord(c)<32 for c in token): raise ContractError('Invalid boolean token')
            if parameter['true_token'] == parameter['false_token']: raise ContractError('Boolean tokens must differ')
        if kind == 'string':
            for key in ('min_length','max_length'):
                if key in parameter and (type(parameter[key]) is not int or not 0<=parameter[key]<=65536): raise ContractError('Invalid string length')
            if parameter.get('min_length',0)>parameter.get('max_length',65536): raise ContractError('Invalid string bounds')
        if 'default' in parameter: parameter_argument(parameter,parameter['default'])
    else:
        # A runtime path is supplied by the application, never a student default.
        if "default" in parameter:
            raise ContractError(f"{location}: runtime_path must not define a default.")
        if parameter.get("visible", False) or parameter.get("editable", False):
            raise ContractError(f"{location}: runtime_path cannot be visible or editable.")


def _validate(data: object) -> None:
    if not isinstance(data, dict):
        raise ContractError("Contract root must be an object.")
    version=data.get('schema_version')
    if not isinstance(version,str) or not version: raise ContractError('Missing or invalid schema_version')
    if version != 'monet-contract/1':
        raise UnsupportedSchemaError('Unsupported contract schema_version; expected monet-contract/1.')
    if set(data)-{'schema_version','backend','name','description','docker','parameters','resources','result_profile','outputs','plots'}:
        raise ContractError('Unsupported contract root fields')
    backend=data.get('backend')
    if not isinstance(backend,dict) or set(backend)!={'id','release'}: raise ContractError('Invalid backend identity')
    for key in ('id','release'): _text(backend,key,'backend')
    if data.get('result_profile') not in ('monet-reports/0.2.1', 'monet-reports/mapped-1', 'monet-reports/0.3.0'): raise ContractError('Unsupported scientific result profile')
    resources=data.get('resources')
    if not isinstance(resources,dict) or set(resources)!={'topologies'}: raise ContractError('Unsupported resource collections')
    topologies=_definitions(resources,'topologies','resources')
    if not topologies: raise ContractError('No topology resources')
    for item in topologies:
        if set(item)!={'id','backend_path','format'}: raise ContractError('Invalid topology descriptor')
        for key in item: _text(item,key,'topology')
        if item['format']!='monet-topology/1' or '..' in PurePosixPath(item['backend_path']).parts or PurePosixPath(item['backend_path']).is_absolute() or ':' in item['backend_path'] or '\\' in item['backend_path']:
            raise ContractError('Unsupported topology resource path/format')
    _text(data, "name", "contract")
    docker = data.get("docker")
    if not isinstance(docker, dict):
        raise ContractError("contract.docker must be an object containing image.")
    if set(docker)!={"image"}: raise ContractError("Unsupported docker fields")
    validate_docker_image(docker.get("image"))
    if ":" not in docker["image"].rsplit("/",1)[-1] and "@sha256:" not in docker["image"]: raise ContractError("Use a versioned Docker image reference.")
    if "description" in data:
        _text(data, "description", "contract")
    parameters = _definitions(data, "parameters", "contract")
    if not parameters:
        raise ContractError("contract.parameters must not be empty.")
    positions = set()
    for parameter in parameters:
        _validate_parameter(parameter)
        if 'resource_ref' in parameter:
            if parameter['resource_ref']!='topologies' or parameter['type']!='choice': raise ContractError('Unsupported resource reference')
            expected={(x['id'],PurePosixPath(x['backend_path']).stem) for x in topologies}
            if {(x['id'],x['token']) for x in parameter['choices']} != expected: raise ContractError('Resource choices contradict topology catalog')
        if 'option' in parameter: continue
        position = parameter.get("position")
        if type(position) is not int or position < 0:
            raise ContractError(f"Parameter {parameter['id']!r}: position must be a non-negative integer.")
        if position in positions:
            raise ContractError(f"Duplicate CLI position {position}.")
        positions.add(position)
    if positions != set(range(len(positions))):
        raise ContractError("CLI positions must be contiguous starting at 0.")

    options=[p['option'] for p in parameters if 'option' in p]
    if len(options)!=len(set(options)): raise ContractError('Duplicate option name')
    outputs = _definitions(data, "outputs", "contract")
    for output in outputs:
        location = f"output {output['id']!r}"
        if output.get('schema_version',data['result_profile']) != data['result_profile']:
            raise ContractError('Incompatible output semantics')
        known_paths={name.removesuffix('.csv'):name for name in
                     ('connections.csv','lightpaths.csv','links.csv','fibers.csv','demands.csv','nodes.csv','devices.csv','p2ps.csv')}
        known_paths.update(summary='summary.txt',node_devices='nodes/devices_node_*.csv')
        if data['result_profile']=='monet-reports/0.2.1' and output['id'] in known_paths and output.get('path')!=known_paths[output['id']]:
            raise ContractError('Output path contradicts installed scientific result profile')
        if set(output)-{'id','path','format','key','schema_version','mapping'}: raise ContractError('Unsupported output fields')
        relative=_text(output,'path',location)
        if PurePosixPath(relative).is_absolute() or '..' in PurePosixPath(relative).parts or ':' in relative or '\\' in relative:
            raise ContractError('Unsafe output path')
        if _text(output, "format", location) not in ("text", "csv"):
            raise ContractError(f"{location}: unsupported format {output['format']!r}.")
        if 'mapping' in output:
            from monet_gui.report_mapping import validate_mapping
            validate_mapping(output['mapping'])
            if output['format'] != 'csv':
                raise ContractError('Mapping requires an explicit CSV path')
        if data['result_profile'] in ('monet-reports/mapped-1','monet-reports/0.3.0') and output['format'] == 'csv' and 'mapping' not in output:
            raise ContractError('Mapped profile requires CSV field metadata')
        if "key" in output:
            key = output["key"]
            if (not isinstance(key, list) or not key
                    or any(not isinstance(column, str) or not column.strip() for column in key)):
                raise ContractError(f"{location}.key must be a non-empty array of column names.")
            if len(set(key)) != len(key):
                raise ContractError(f"{location}.key contains duplicate column names.")

    output_ids = {output["id"] for output in outputs}
    for plot in _definitions(data, "plots", "contract"):
        location = f"plot {plot['id']!r}"
        if set(plot)-{"id","title","type","source","x","y","unit","compare","presentation"}: raise ContractError("Unsupported report-binding fields")
        from monet_gui.plot_presentation_config import validate_presentation
        try:
            validate_presentation(plot['id'], plot.get('presentation', {}))
        except ValueError as error:
            raise ContractError(str(error)) from error
        if not (set(plot) - {'id', 'presentation'}):
            continue
        if plot['id'] != 'link_utilization_box':
            raise ContractError(f'{location}: only presentation metadata is supported for this plot.')
        for field in ("title", "type", "source", "x", "y"):
            _text(plot, field, location)
        if plot["type"] != "box":
            raise ContractError(f"{location}: unsupported plot type {plot['type']!r}.")
        if plot["source"] not in output_ids:
            raise ContractError(f"{location}: unknown output source {plot['source']!r}.")
        for field in ("unit", "compare"):
            if field in plot:
                _text(plot, field, location)
