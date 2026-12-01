"""Lazy field mapping only: no metric calculation or scientific equivalence inference."""
from copy import deepcopy
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re
from pathlib import PurePosixPath
from fnmatch import fnmatchcase
from types import MappingProxyType
from monet_gui.backend_contract import parse_contract
from monet_gui.application.result_reader import ResultReader, ResultReadError
import json


@dataclass(frozen=True)
class NormalizedReport:
    profile: str
    fields: tuple
    raw: object
    rows: tuple

    def require(self, expected):
        """Engineering signature: id -> (type, unit), optionally including semantic_version."""
        fields = {f['id']: f for f in self.fields}
        for name, signature in expected.items():
            f = fields.get(name)
            if f is None or f['column'] not in self.raw.columns or (f['type'], f['unit'], f['semantic_version'])[:len(signature)] != signature or len(signature) not in (2,3):
                raise ResultReadError(f'Incompatible semantic field: {name}')
        return self


class NormalizedReports:
    def __init__(self, reader: ResultReader, contract):
        # Revalidate/copy mutable contract dictionaries once; construction does no I/O.
        self.contract = parse_contract(json.dumps(contract.data).encode())
        self.reader = reader
        self._outputs = deepcopy({o['id']: o for o in self.contract.outputs})
        self._cache = {}

    def clear_cache(self):
        self._cache.clear()
        self.reader.clear_cache()

    def read(self, output_id, *, relative_path=None):
        key = (output_id, relative_path)
        if key in self._cache:
            return self._cache[key]
        output = self._outputs.get(output_id)
        if output is None or 'mapping' not in output:
            raise ResultReadError(f'No validated mapping for {output_id}')
        mapping = output['mapping']; fields = mapping['fields']
        path = output['path'] if relative_path is None else str(PurePosixPath(relative_path))
        if not fnmatchcase(path, output['path']):
            raise ResultReadError('Report path does not match declared output')
        raw = self.reader._parse_csv(path, fields=fields)
        rows = []
        for line, row in enumerate(raw.rows, 2):
            values = {}
            for field in fields:
                value = row.get(field['column'])
                try:
                    if value is None or value in field.get('missing_tokens', []):
                        converted = None
                    elif field['type'] == 'string':
                        if value == '': raise ValueError('undeclared empty value')
                        converted = value
                    elif field['type'] == 'boolean':
                        if value not in ('true', 'false'): raise ValueError('expected true/false')
                        converted = value == 'true'
                    elif field['type'] == 'integer':
                        if re.fullmatch(r'-?[0-9]+', value) is None: raise ValueError('expected integer')
                        converted = int(value)
                    else:
                        if re.fullmatch(r'[-+]?(?:[0-9]+(?:\.[0-9]*)?(?:[eE][-+]?[0-9]+)?|\.[0-9]+(?:[eE][-+]?[0-9]+)?|(?i:inf(?:inity)?|s?nan))', value) is None: raise ValueError('expected decimal')
                        converted = Decimal(value)  # Retain NaN/Infinity; no scientific exclusion policy here.
                except (ValueError, InvalidOperation) as error:
                    raise ResultReadError(f'{output_id} line {line}, {field["id"]}: {error}') from error
                values[field['id']] = converted
            rows.append(MappingProxyType(values))
        frozen = tuple(MappingProxyType({**f, 'missing_tokens': tuple(f.get('missing_tokens', []))}) for f in fields)
        result = NormalizedReport(mapping['profile'], frozen, raw, tuple(rows))
        self._cache[key] = result
        return result
