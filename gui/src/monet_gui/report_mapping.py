"""Qt-free validation of declarative, non-executable CSV field mappings."""
import re


def validate_mapping(mapping):
    if not isinstance(mapping, dict) or set(mapping) != {'version', 'profile', 'fields'}:
        raise ValueError('Unsupported report mapping metadata')
    if mapping['version'] != 'monet-fields/1':
        raise ValueError('Unsupported field mapping version')
    if not isinstance(mapping['profile'], str) or not mapping['profile'].strip():
        raise ValueError('Explicit report mapping profile required')
    fields = mapping['fields']
    if not isinstance(fields, list) or not fields:
        raise ValueError('Nonempty report fields required')
    ids, columns = set(), set()
    for field in fields:
        required = {'id', 'column', 'type', 'unit', 'description', 'required', 'semantic_version'}
        if not isinstance(field, dict) or not required <= set(field) or set(field) - required - {'missing_tokens'}:
            raise ValueError('Unsupported field metadata')
        for key in ('id', 'column', 'description', 'semantic_version'):
            if not isinstance(field[key], str) or not field[key].strip() or any(ord(c)<32 for c in field[key]):
                raise ValueError(f'Invalid field {key}')
        if re.fullmatch(r'[a-z][a-z0-9_]*', field['id']) is None:
            raise ValueError('Invalid semantic field ID')
        if field['id'] in ids or field['column'] in columns:
            raise ValueError('Duplicate field ID or source column')
        ids.add(field['id']); columns.add(field['column'])
        if field['type'] not in ('string', 'integer', 'decimal', 'boolean'):
            raise ValueError('Unsupported field type')
        if not isinstance(field['unit'], str) or type(field['required']) is not bool:
            raise ValueError('Explicit unit and boolean required flag needed')
        missing = field.get('missing_tokens', [])
        if not isinstance(missing, list) or any(not isinstance(x, str) for x in missing) or len(set(missing)) != len(missing):
            raise ValueError('Invalid missing tokens')
