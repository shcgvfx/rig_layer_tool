"""Utility nodes: dependency nodes that live outside every configured root.

Deleting a rig group also deletes the dependency nodes that only exist to serve
it: a `reverse` node behind an FK/IK switch, a `multiplyDivide` that shapes a
weight. They sit outside every root, so no node row describes them and they
used to come back as a blocked connection instead of a recreated node.

A utility row stores the absolute path, the node type and the attributes that
are not driven, and is recreated by name. Nodes Maya rebuilds on its own
(constraint outputs, unit conversions, anim curves, set memberships) are left
out on purpose: capturing them would duplicate what the owning row creates.
"""
from __future__ import annotations

from typing import Any, Dict, Tuple

from ..scene import CONSTRAINT_TYPES
from ..schema import BLOCKED, OK, UNSUPPORTED, Row

# Never captured as a utility row: another row kind owns them, or Maya creates
# them again by itself.
SKIP_TYPES = frozenset(CONSTRAINT_TYPES) | frozenset((
    'ikHandle', 'ikEffector', 'skinCluster', 'dagPose', 'objectSet',
    'shadingEngine', 'unitConversion', 'animCurveUA', 'animCurveUL',
    'animCurveUU', 'animCurveUT', 'animCurveTA', 'animCurveTL',
    'timeToUnitConversion', 'time1'))


def capture(scene, path: str, ctx, kind: str = 'utility') -> Row:
    node_type = scene.node_type(path)
    structure: Dict[str, Any] = {
        'path': scene.long(path) or path,
        'type': node_type,
        'name': path.rsplit('|', 1)[-1],
        'parent': scene.parent(path) or '',
        'attrs': scene.node_attrs(path)}
    return Row(id='utility:' + structure['path'], kind='utility', structure=structure,
               source={'tool': 'capture'})


def precheck(scene, row: Row, ctx) -> Tuple[str, str]:
    structure = row.structure
    path = structure.get('path')
    node_type = structure.get('type')
    if not path or not node_type:
        return UNSUPPORTED, 'utility row needs a path and a type'
    if node_type in SKIP_TYPES:
        return UNSUPPORTED, 'not a utility node: ' + node_type
    if scene.exists(path):
        actual = scene.node_type(path)
        if actual != node_type:
            return BLOCKED, 'type mismatch: expected {}, found {}'.format(node_type, actual)
        return OK, 'already exists'
    return OK, 'will create'


def apply(scene, row: Row, ctx) -> None:
    structure = row.structure
    path = structure['path']
    if not scene.exists(path):
        parent = structure.get('parent') or None
        created = scene.create_node(structure['type'], structure['name'], parent)
        ctx.journal.note_created(created)
        ctx.journal.record({'op': 'create', 'path': created, 'type': structure['type'],
                            'parent': parent or ''})
        if created != path:
            # Maya renames a node whose name is taken. The row still works
            # because every reference resolves through the created path, but the
            # difference has to be visible.
            ctx.notes.append('utility {} was created as {}'.format(path, created))
    for attr, value in (structure.get('attrs') or {}).items():
        plug = path + '.' + attr
        if not scene.has_attr(plug) or scene.src_of(plug):
            continue
        scene.set_attr(plug, value)
