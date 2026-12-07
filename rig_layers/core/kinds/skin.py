"""Skin clusters on a captured shape.

A curve driven by a spline IK is bound to its joints by a skin cluster, and the
cluster is a dependency node outside every root: deleting the joints deletes it.
The bind pose is not captured, because `skinCluster` recreates it.
"""
from __future__ import annotations

from typing import Any, Dict, Tuple

from ..schema import BLOCKED, OK, UNSUPPORTED, Row


def capture(scene, path: str, ctx, kind: str = 'skin') -> Row:
    info = scene.skin_info(path)
    geometry = info.get('geometry') or ''
    if not geometry:
        raise ValueError('skin cluster without geometry: ' + path)
    structure: Dict[str, Any] = {
        'name': path.rsplit('|', 1)[-1],
        'geometry': ctx.ref_spec(geometry),
        'influences': [ctx.ref_spec(item) for item in info.get('influences') or []],
        'weights': info.get('weights') or []}
    return Row(id='skin:' + structure['name'], kind='skin', structure=structure,
               source={'tool': 'capture'})


def precheck(scene, row: Row, ctx) -> Tuple[str, str]:
    structure = row.structure
    geometry = ctx.resolve_node(structure.get('geometry'))
    if not geometry.ok:
        return geometry.status, 'geometry: ' + geometry.reason
    influences = structure.get('influences') or []
    if not influences:
        return UNSUPPORTED, 'skin cluster without influences'
    for item in influences:
        resolution = ctx.resolve_node(item)
        if not resolution.ok:
            return resolution.status, 'influence: ' + resolution.reason
    return OK, ''


def apply(scene, row: Row, ctx) -> None:
    structure = row.structure
    geometry = ctx.resolve_node(structure['geometry']).path
    influences = [ctx.resolve_node(item).path
                  for item in structure.get('influences') or []]
    if not geometry or not influences:
        raise ValueError('skin cluster needs a geometry and influences')
    node = scene.create_skin_cluster(influences, geometry, structure.get('name') or '')
    ctx.journal.note_created(node)
    ctx.journal.record({'op': 'create', 'path': node, 'type': 'skinCluster',
                        'parent': ''})
    ctx.remember(row.id, node)
    scene.set_skin_weights(node, structure.get('weights') or [])
