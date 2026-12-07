"""Read-only adapter for maya_skeleton_constraints version 1."""
from __future__ import annotations

from typing import Any, Dict, Optional

from ..schema import Layer, SchemaError
from .common import convert_constraint_records

SOURCE_FORMAT = 'maya_skeleton_constraints'
SOURCE_VERSION = 1


def convert(data: Dict[str, Any], roots: Dict[str, str], layer_id: str = 'L_v1_constraints',
            default_root: str = 'skeleton', source_path: str = '') -> Layer:
    if data.get('format') != SOURCE_FORMAT:
        raise SchemaError('not a {} document'.format(SOURCE_FORMAT))
    if data.get('version') != SOURCE_VERSION:
        raise SchemaError('unsupported {} version: {}'.format(SOURCE_FORMAT,
                                                              data.get('version')))
    rows = convert_constraint_records(
        data.get('constraints') or [], data.get('controllers') or [], roots, layer_id,
        default_root=default_root, use=True,
        source={'format': SOURCE_FORMAT, 'version': SOURCE_VERSION, 'file': source_path})
    skipped = data.get('skipped') or []
    return Layer(id=layer_id, tab=3, scope=default_root, requires=[], rows=rows,
                 note='converted from {} v{}; {} source entries were skipped'.format(
                     SOURCE_FORMAT, SOURCE_VERSION, len(skipped)))
