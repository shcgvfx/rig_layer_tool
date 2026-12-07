"""Node kinds: joint, transform, controller, locator, mesh.

Locks are captured for information only. They are never applied and never
removed, so a locked destination is reported as blocked instead of being
unlocked behind the user's back.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from ..schema import AMBIGUOUS, BLOCKED, MISSING, OK, UNSUPPORTED, Row
from ..scene import CONSTRAINT_TYPES, TRANSFORM_ATTRS

NODE_KINDS = ('joint', 'transform', 'controller', 'locator', 'mesh')
NODE_TYPE = {'joint': 'joint', 'transform': 'transform', 'controller': 'transform',
             'locator': 'transform', 'mesh': 'transform'}
VALUE_ATTRS = {
    'joint': ('translate', 'rotate', 'scale', 'jointOrient'),
    'transform': ('translate', 'rotate', 'scale'),
    'controller': ('translate', 'rotate', 'scale'),
    'locator': ('translate', 'rotate', 'scale'),
    'mesh': ('translate', 'rotate', 'scale'),
}


def classify(scene, path: str) -> Optional[str]:
    node_type = scene.node_type(path)
    if node_type == 'joint':
        return 'joint'
    if node_type == 'ikHandle':
        return 'ik_handle'
    if node_type in CONSTRAINT_TYPES:
        return 'constraint'
    if node_type != 'transform':
        return None
    shapes = scene.shape_types(path)
    if 'nurbsCurve' in shapes:
        return 'controller'
    if 'locator' in shapes:
        return 'locator'
    if 'mesh' in shapes:
        return 'mesh'
    return 'transform'


def capture(scene, path: str, ctx, kind: str) -> Row:
    ref = ctx.ref_for(path)
    structure: Dict[str, Any] = {'locks': {}, 'user_attrs': scene.user_attrs(path)}
    parent_path = scene.parent(path)
    if parent_path:
        inside = any(parent_path == root or parent_path.startswith(root + '|')
                     for root in ctx.resolver.roots.values())
        if inside:
            structure['parent_ref'] = ctx.ref_for(parent_path).to_dict()
        else:
            # A parent outside every configured root is a boundary: it must
            # already exist and is never captured or created.
            structure['parent_boundary'] = parent_path
    for attr in TRANSFORM_ATTRS:
        plug = path + '.' + attr
        if scene.has_attr(plug) and scene.is_locked(plug):
            structure['locks'][attr] = True
    if kind == 'controller':
        structure['shapes'] = scene.curve_shapes(path)
    elif kind == 'locator':
        structure['local_scale'] = scene.shape_attr(path, 'locator', 'localScale')
        structure['override_color'] = scene.shape_attr(path, 'locator', 'overrideColor')
    elif kind == 'mesh':
        structure['shapes'] = scene.mesh_shapes(path)
    values: Dict[str, Any] = {}
    for attr in VALUE_ATTRS[kind]:
        plug = path + '.' + attr
        if not scene.has_attr(plug) or scene.src_of(plug):
            continue
        values[attr] = scene.get_attr(plug)
    return Row(id=ctx.row_id(kind, ref), kind=kind, ref=ref, structure=structure,
               values=values, source={'tool': 'capture'})


def _ensure_groups(scene, path: str, ctx) -> str:
    """Create every missing level of an absolute path as a plain transform.

    Only the levels that are missing are created, and only as empty transforms:
    a group that already exists is never touched, renamed or reparented. Every
    created group is journalled, so Revert removes it again.
    """
    journal = ctx.journal
    prefix = '|' if path.startswith('|') else ''
    current = ''
    for part in [item for item in path.split('|') if item]:
        wanted = (current + '|' + part) if current else (prefix + part)
        if scene.exists(wanted):
            current = wanted
            continue
        created = scene.create_node('transform', part, current or None)
        # Maya hands back a short name when the long form is ambiguous, and a
        # short name must never become the parent of the next level.
        leaf = created.rsplit('|', 1)[-1]
        made = scene.long(created) or ((current + '|' + leaf) if current else prefix + leaf)
        journal.note_created(made)
        journal.record({'op': 'create', 'path': made, 'type': 'transform',
                        'parent': current or ''})
        current = made
    return current or path


def _ensure_boundary(scene, boundary: str, ctx) -> str:
    """Create the groups a boundary parent needs, journalled so Revert removes them.

    A boundary group sits outside every root, so no row in the layer describes
    it.
    """
    return _ensure_groups(scene, boundary, ctx)


def _intended_path(ctx, ref) -> str:
    """The path a parent ref points at, even when nothing is there yet."""
    if not isinstance(ref, dict):
        return ''
    try:
        root = ctx.resolver.root_path(str(ref.get('root') or ''))
    except KeyError:
        return ''
    rel = str(ref.get('rel') or '')
    return root + '|' + rel if rel else ''


def _expected_path(ctx, row) -> str:
    """The exact path a row's ref points at, or '' when it stores no relative path."""
    if row.ref is None or not row.ref.rel:
        return ''
    try:
        root = ctx.resolver.root_path(row.ref.root)
    except KeyError:
        return ''
    return root + '|' + row.ref.rel


def _use_existing(scene, row, ctx, path: str, parent_path: str) -> bool:
    """False when a leaf name match somewhere else must not be reused.

    A ref falls back to the unique leaf name under its root when the exact
    relative path is not there. On a rig that repeats a name at two depths
    that fallback can pick the wrong node, and reparenting it would move an
    unrelated node, or even try to parent it under its own child. The match is
    therefore only reused when it already sits under the expected parent.
    """
    expected = _expected_path(ctx, row)
    if not expected or path == expected:
        return True
    wanted = parent_path or _intended_path(ctx, row.structure.get('parent_ref'))
    if not wanted:
        return True
    current = scene.parent(path)
    if not current:
        return False
    # Both sides are normalised, so a short name or a namespace difference
    # cannot make an existing node look like a stranger.
    return (scene.long(current) or current) == (scene.long(wanted) or wanted)


def _is_own_child(scene, node: str, parent: str) -> bool:
    """True when parenting node under parent would close a loop.

    Maya refuses this with an exception, and an exception rolls the whole
    transaction back, so it is detected before anything changes. The parent
    chain is walked instead of the descendants, which keeps the check cheap on
    a large rig.
    """
    if not node or not parent:
        return False
    node_long = scene.long(node) or node
    parent_long = scene.long(parent) or parent
    if parent_long == node_long or parent_long.startswith(node_long + '|'):
        return True
    current = parent_long
    seen: set = set()
    while current and current not in seen:
        seen.add(current)
        try:
            current = scene.parent(current) or ''
        except Exception:
            return False
        if current == node_long:
            return True
    return False


def _parent_path(scene, row, ctx) -> Tuple[str, str, str]:
    boundary = row.structure.get('parent_boundary')
    if boundary:
        if scene.exists(boundary):
            return boundary, OK, ''
        if ctx.options.get('create_boundary'):
            return boundary, OK, 'will create boundary parent: ' + boundary
        return boundary, MISSING, ('boundary parent not in scene: {} (tick "Create '
                                   'missing boundary parents", or create the group '
                                   'first)'.format(boundary))
    parent_ref = row.structure.get('parent_ref')
    if not parent_ref:
        try:
            root = ctx.resolver.root_path(row.ref.root)
        except KeyError as error:
            return '', BLOCKED, str(error.args[0]) if error.args else str(error)
        if scene.exists(root):
            return root, OK, ''
        if ctx.options.get('create_parents'):
            return root, OK, 'will create root group: ' + root
        return root, MISSING, 'root group not in scene: {} (tick "Create missing ' \
                              'parent groups")'.format(root)
    resolution = ctx.resolve_ref(parent_ref)
    if (ctx.status_pass and resolution.status == MISSING
            and ctx.will_be_created(parent_ref)):
        return '', OK, 'parent will be created in this run'
    if resolution.status == MISSING and ctx.options.get('create_parents'):
        intended = _intended_path(ctx, parent_ref)
        if intended:
            return intended, OK, 'will create parent group: ' + intended
    return resolution.path, resolution.status, resolution.reason


def precheck(scene, row: Row, ctx) -> Tuple[str, str]:
    for spec in row.structure.get('user_attrs') or []:
        if spec.get('type') == 'unsupported':
            return UNSUPPORTED, 'unsupported custom attribute: {}'.format(spec.get('name'))
        if not spec.get('name') or not spec.get('type'):
            return UNSUPPORTED, 'custom attribute without a name or type: {!r}'.format(spec)
        if spec.get('type') == 'enum' and not spec.get('enum'):
            # Blocked here instead of failing mid apply and rolling the whole
            # transaction back.
            return UNSUPPORTED, 'enum attribute without values: {}'.format(spec.get('name'))
    parent_path, parent_status, parent_reason = _parent_path(scene, row, ctx)
    if parent_status != OK:
        return parent_status, 'parent: ' + parent_reason
    note = parent_reason
    resolution = ctx.resolver.resolve(row.ref)
    if resolution.status in (AMBIGUOUS, BLOCKED):
        return resolution.status, resolution.reason
    if resolution.ok and not _use_existing(scene, row, ctx, resolution.path, parent_path):
        return OK, '; '.join(item for item in (
            'will create at ' + _expected_path(ctx, row), note) if item)
    if resolution.ok:
        if _is_own_child(scene, resolution.path, parent_path):
            # Maya refuses this with an exception, and an exception rolls the
            # whole transaction back. Report the row instead.
            return BLOCKED, ('cannot parent {} under its own child {}'.format(
                resolution.path, parent_path))
        if row.pose:
            for attr in row.values:
                plug = resolution.path + '.' + attr
                if not scene.has_attr(plug):
                    continue
                if scene.is_locked(plug):
                    return BLOCKED, 'locked: ' + plug
                if scene.src_of(plug):
                    return BLOCKED, 'already driven: ' + plug
        return OK, note
    if resolution.status != MISSING:
        return resolution.status, resolution.reason
    return OK, '; '.join(item for item in ('will create', note) if item)


def apply(scene, row: Row, ctx) -> None:
    journal = ctx.journal
    parent_path, parent_status, _reason = _parent_path(scene, row, ctx)
    if parent_path and parent_status == OK and not scene.exists(parent_path):
        # The precheck allowed a missing parent, so its groups are created here
        # and journalled. An existing group is never touched.
        parent_path = _ensure_groups(scene, parent_path, ctx)
    resolution = ctx.resolver.resolve(row.ref)
    reuse = resolution.ok and _use_existing(scene, row, ctx, resolution.path, parent_path)
    if reuse:
        path = resolution.path
        if _is_own_child(scene, path, parent_path):
            raise ValueError('cannot parent {} under its own child {}'.format(
                path, parent_path))
        if parent_path and scene.parent(path) != parent_path:
            before = scene.parent(path)
            path = scene.reparent(path, parent_path)
            journal.record({'op': 'reparent', 'path': path, 'before': before,
                            'after': parent_path})
    else:
        node_type = NODE_TYPE[row.kind]
        path = scene.create_node(node_type, row.ref.name, parent_path or None)
        journal.note_created(path)
        journal.record({'op': 'create', 'path': path, 'type': node_type,
                        'parent': parent_path or ''})
        if resolution.ok:
            # The same name already exists somewhere else under the root. It is
            # left alone and a new node is created, so the log says so.
            ctx.notes.append('{} already exists at {}; created {} instead'.format(
                row.ref.name, resolution.path, path))
    ctx.remember(row.id, path)
    for spec in row.structure.get('user_attrs') or []:
        plug = path + '.' + spec['name']
        if scene.has_attr(plug):
            continue
        scene.add_attr(path, spec)
        journal.record({'op': 'add_attr', 'path': path, 'attr': spec['name']})
    if row.kind == 'controller' and not scene.curve_shapes(path):
        for spec in row.structure.get('shapes') or []:
            scene.create_curve(path, spec)
    if row.kind == 'mesh':
        specs = row.structure.get('shapes') or []
        if not specs:
            if row.structure.get('geometry') == 'excluded':
                # Written before the mesh shapes were exported. Nothing is
                # invented here: the row still restores its transform.
                ctx.notes.append('{} was exported without its mesh shapes; '
                                 're-export it to restore the geometry'.format(path))
        elif not scene.mesh_shapes(path):
            for spec in specs:
                shape = scene.create_mesh(path, spec)
                # The transform may have existed already, so the shape is
                # journalled on its own and Revert removes it again.
                journal.note_created(shape)
                journal.record({'op': 'create', 'path': shape, 'type': 'mesh',
                                'parent': path})
    if row.kind == 'locator':
        for attr, key in (('localScale', 'local_scale'),
                          ('overrideColor', 'override_color')):
            value = row.structure.get(key)
            if value is None or scene.shape_attr(path, 'locator', attr) is not None:
                continue
            scene.set_shape_attr(path, 'locator', attr, value)
    if not row.pose:
        return
    for attr, value in row.values.items():
        plug = path + '.' + attr
        if not scene.has_attr(plug):
            continue
        before = scene.get_attr(plug)
        if before == value:
            continue
        attr_type = 'double3' if isinstance(value, (list, tuple)) else None
        scene.set_attr(plug, value, type=attr_type)
        journal.record({'op': 'attr', 'plug': plug, 'before': before, 'after': value,
                        'before_type': scene.attr_type(plug)})
