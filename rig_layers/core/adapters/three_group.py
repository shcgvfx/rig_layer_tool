"""Read-only adapter for maya_three_group_constraints.

The source marks its own mapping as not behaviorally verified, so converted
rows are unchecked by default.
"""
from __future__ import annotations

from typing import Any, Dict

from ..schema import Layer, SchemaError
from .common import convert_constraint_records

SOURCE_FORMAT = 'maya_three_group_constraints'
SOURCE_VERSION = 1
NOTE = 'converted from an unverified mapping; review before applying'


def convert(data: Dict[str, Any], roots: Dict[str, str], layer_id: str = 'L_three_group',
            default_root: str = 'system', source_path: str = '') -> Layer:
    if data.get('format') != SOURCE_FORMAT:
        raise SchemaError('not a {} document'.format(SOURCE_FORMAT))
    if data.get('version') != SOURCE_VERSION:
        raise SchemaError('unsupported {} version: {}'.format(SOURCE_FORMAT,
                                                              data.get('version')))
    rows = convert_constraint_records(
        data.get('constraints') or [], data.get('controllers') or [], roots, layer_id,
        default_root=default_root, use=False,
        source={'format': SOURCE_FORMAT, 'version': SOURCE_VERSION, 'file': source_path},
        note=NOTE)
    return Layer(id=layer_id, tab=3, scope=default_root, requires=[], rows=rows,
                 note=NOTE)
