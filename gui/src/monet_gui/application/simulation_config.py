"""Qt-free typed configuration validation and literal argv generation."""
from monet_gui.backend_contract import BackendContract


def parameter_order(parameter):
    return (1, parameter['option']) if 'option' in parameter else (0, parameter['position'])


def parameter_argument(parameter, value):
    identifier=parameter['id'];kind=parameter['type']
    if kind=='integer':
        if type(value) is not int: raise ValueError(f'Parameter {identifier!r} must be an integer.')
        if value<parameter.get('minimum',-2**31): raise ValueError(f'Parameter {identifier!r} must be >= {parameter.get("minimum",-2**31)}.')
        if value>parameter.get('maximum',2**31-1): raise ValueError(f'Parameter {identifier!r} must be <= {parameter.get("maximum",2**31-1)}.')
        text=str(value)
    elif kind=='choice':
        choices={c['id']:c['token'] for c in parameter['choices']}
        if not isinstance(value,str) or value not in choices: raise ValueError(f'Invalid choice for parameter {identifier!r}: {value!r}.')
        text=choices[value]
    elif kind=='boolean':
        if type(value) is not bool: raise ValueError(f'Parameter {identifier!r} must be boolean.')
        text=parameter['true_token'] if value else parameter['false_token']
    elif kind in ('string','runtime_path'):
        if not isinstance(value,str): raise ValueError('Runtime path must be a non-empty string.' if kind=='runtime_path' else f'Parameter {identifier!r} must be a string.')
        if kind=='runtime_path' and not value.strip(): raise ValueError('Runtime path must be a non-empty string.')
        if not parameter.get('min_length',0)<=len(value)<=parameter.get('max_length',65536): raise ValueError('Invalid string length')
        text=value
    else: raise ValueError(f'Unsupported parameter type {kind!r} for {identifier!r}')
    if any(ord(c)<32 for c in text): raise ValueError(f'Argument {identifier} must not contain NUL or control characters.')
    return text


def build_simulator_arguments(contract: BackendContract, selections=None, *, runtime_paths=None):
    selections={} if selections is None else selections
    runtime_paths={} if runtime_paths is None else runtime_paths
    if not isinstance(selections,dict) or not isinstance(runtime_paths,dict): raise ValueError('Selections and runtime_paths must be dictionaries.')
    definitions={p['id']:p for p in contract.parameters}
    for key in selections:
        if key not in definitions: raise ValueError(f'Unknown selection parameter {key!r}.')
        if definitions[key]['type']=='runtime_path': raise ValueError(f'Parameter {key!r} must be supplied through runtime_paths.')
    for key in runtime_paths:
        if key not in definitions: raise ValueError(f'Unknown runtime path parameter {key!r}.')
        if definitions[key]['type']!='runtime_path': raise ValueError(f'Parameter {key!r} is not a runtime_path.')
    arguments=[]
    for p in sorted(contract.parameters,key=parameter_order):
        source=runtime_paths if p['type']=='runtime_path' else selections
        if p['id'] in source: value=source[p['id']]
        elif p['type']!='runtime_path' and 'default' in p: value=p['default']
        elif 'option' in p and not p.get('required',True): continue
        elif p['type']=='runtime_path': raise ValueError(f'Missing runtime path for parameter {p["id"]!r}.')
        else: raise ValueError(f'Missing required value for parameter {p["id"]!r}.')
        text=parameter_argument(p,value)
        if 'option' in p:
            arguments.extend([p['option'],text] if p.get('option_style','separate')=='separate' else [p['option']+'='+text])
        else: arguments.append(text)
    return arguments
