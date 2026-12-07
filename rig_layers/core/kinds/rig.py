"""Rig relation kinds: constraint, ik_handle, connection, driven_key."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from ..schema import BLOCKED, MISSING, OK, UNSUPPORTED, Row
from ..scene import CONSTRAINT_CHANNELS, CONSTRAINT_TYPES, MAINTAIN_OFFSET_KINDS


def _leaf(path: str) -> str:
    return path.rsplit('|', 1)[-1]


def _ref_dict(ctx, path: str) -> Dict[str, Any]:
    return ctx.ref_spec(path)


def _plug_spec(ctx, plug: str) -> Optional[Dict[str, Any]]:
    if not plug or '.' not in plug:
        return None
    path, attr = plug.rsplit('.', 1)
    if not ctx.scene.exists(path):
        return None
    return {'ref': _ref_dict(ctx, path), 'attr': attr}


# ------------------------------------------------------------------ constraint
def _capture_constraint(scene, path: str, ctx, kind: str) -> Row:
    node_type = scene.node_type(path)
    info = scene.constraint_info(path, node_type)
    # The parent is where the node lives; the destination is what it drives.
    # A rig can keep a constraint node under a sibling of the node it
    # constrains, so the destination comes from the constraint outputs.
    parent_path = scene.parent(path) or ''
    destination = scene.constraint_destination(path) or parent_path
    targets = []
    for item in info['targets']:
        entry: Dict[str, Any] = {'ref': _ref_dict(ctx, item['node'])}
        if item.get('weight_source'):
            spec = _plug_spec(ctx, item['weight_source'])
            if spec:
                entry['weight_source'] = spec
        if item.get('weight') is not None:
            entry['weight'] = item['weight']
        if item.get('offsets'):
            entry['offsets'] = item['offsets']
        targets.append(entry)
    outputs = []
    for attr in ('constraintTranslate', 'constraintRotate', 'constraintScale'):
        for axis in 'XYZ':
            plug = path + '.' + attr + axis
            if not scene.has_attr(plug):
                continue
            for target_plug in scene.dsts_of(plug):
                target_path, target_attr = target_plug.rsplit('.', 1)
                outputs.append({'source': attr + axis,
                                'destination': _ref_dict(ctx, target_path),
                                'destination_attr': target_attr})
    structure = {'type': node_type, 'name': _leaf(path),
                 'destination': _ref_dict(ctx, destination) if destination else None,
                 'parent': _ref_dict(ctx, parent_path) if parent_path else None,
                 'targets': targets, 'axes': info['axes'],
                 'outputs': outputs,
                 'settings': info['settings'], 'offset_policy': 'stored'}
    ref = ctx.ref_for(path)
    return Row(id=ctx.row_id('constraint', ref), kind='constraint', ref=ref,
               structure=structure, source={'tool': 'capture'})


def _constraint_precheck(scene, row: Row, ctx) -> Tuple[str, str]:
    structure = row.structure
    kind = structure.get('type')
    if kind not in CONSTRAINT_TYPES:
        return UNSUPPORTED, 'unsupported constraint type: {}'.format(kind)
    destination = structure.get('destination')
    if not destination:
        return BLOCKED, 'constraint has no destination'
    resolution = ctx.resolve_node(destination)
    if not resolution.ok:
        return resolution.status, 'destination: ' + resolution.reason
    parent = structure.get('parent')
    if parent:
        parent_resolution = ctx.resolve_node(parent)
        if not parent_resolution.ok:
            return parent_resolution.status, 'parent: ' + parent_resolution.reason
    for target in structure.get('targets') or []:
        target_resolution = ctx.resolve_node(target['ref'])
        if not target_resolution.ok:
            return target_resolution.status, 'target: ' + target_resolution.reason
    for channel, axes in ((structure.get('axes') or {}).items() if resolution.path
                           else ()):
        for axis in axes:
            plug = '{}.{}{}'.format(resolution.path, channel, str(axis).upper())
            if not scene.has_attr(plug):
                continue
            if scene.is_locked(plug):
                return BLOCKED, 'locked: ' + plug
            if scene.src_of(plug):
                return BLOCKED, 'already driven: ' + plug
    return OK, ''


def _constraint_apply(scene, row: Row, ctx) -> None:
    structure = row.structure
    kind = structure['type']
    destination = ctx.resolve_node(structure['destination']).path
    targets_spec = structure.get('targets') or []
    stored_parent = (ctx.resolve_node(structure['parent']).path
                     if structure.get('parent') else '')
    existing = _existing_constraint(scene, kind, structure.get('name') or '',
                                    (stored_parent, destination))
    if existing:
        # The node this row builds is already in the scene, so nothing is
        # created and nothing is journalled for Revert.
        ctx.remember(row.id, existing)
        _restore_outputs(scene, row, ctx, existing)
        return
    if not targets_spec:
        # A rig can keep an orphan constraint with no targets at all. The
        # constraint command refuses to build one, so the node is created bare
        # and parented the way the source scene stores it.
        parent_path = (ctx.resolve_node(structure['parent']).path
                       if structure.get('parent') else destination)
        node = scene.create_bare_constraint(kind, structure.get('name') or '',
                                            parent_path or destination)
        ctx.journal.note_created(node)
        ctx.journal.record({'op': 'create', 'path': node, 'type': kind,
                            'parent': destination})
        ctx.remember(row.id, node)
        _restore_outputs(scene, row, ctx, node)
        return
    targets = [ctx.resolve_node(item['ref']).path for item in targets_spec]
    axes = structure.get('axes') or {}
    options: Dict[str, Any] = {}
    if kind in MAINTAIN_OFFSET_KINDS:
        options['maintainOffset'] = structure.get('offset_policy') == 'compute_on_import'
    if structure.get('name'):
        options['name'] = structure['name']
    for channel, flag in (('translate', 'skipTranslate'), ('rotate', 'skipRotate')):
        if channel in CONSTRAINT_CHANNELS.get(kind, ()):
            skipped = [axis for axis in 'xyz' if axis not in axes.get(channel, list('xyz'))]
            if skipped and kind == 'parentConstraint':
                options[flag] = skipped
            elif skipped:
                options['skip'] = skipped
    node = scene.make_constraint(kind, targets, destination, **options)
    node = _restore_parent(scene, row, ctx, node)
    ctx.journal.note_created(node)
    ctx.journal.record({'op': 'create', 'path': node, 'type': kind, 'parent': destination})
    ctx.remember(row.id, node)
    aliases = scene.constraint_aliases(node, kind)
    indices = scene.constraint_target_indices(node)
    for item, alias, index in zip(structure.get('targets') or [], aliases, indices):
        if item.get('weight_source'):
            plug, status, reason = ctx.resolve_plug(item['weight_source'])
            if status == OK and plug:
                scene.connect(plug, node + '.' + alias)
            elif item.get('weight') is not None:
                # A layer from an older build carries no row that recreates the
                # source node. Losing the constraint used to take every joint it
                # positions with it, so the stored weight is applied instead.
                ctx.notes.append(
                    'weight source missing for {}: {}; used the stored weight {}'
                    .format(node + '.' + alias, reason, item['weight']))
                scene.set_attr(node + '.' + alias, item['weight'])
            else:
                raise ValueError('weight source: ' + reason)
        elif item.get('weight') is not None:
            scene.set_attr(node + '.' + alias, item['weight'])
        for attr, value in (item.get('offsets') or {}).items():
            plug = '{}.target[{}].{}'.format(node, index, attr)
            if scene.has_attr(plug):
                scene.set_attr(plug, value, type='double3')
    for attr, value in (structure.get('settings') or {}).items():
        plug = node + '.' + attr
        if scene.has_attr(plug):
            scene.set_attr(plug, value,
                           type='double3' if isinstance(value, (list, tuple)) else None)
    _restore_outputs(scene, row, ctx, node)


def _restore_parent(scene, row: Row, ctx, node: str) -> str:
    """Move a constraint node under the parent the source scene stored.

    Maya parents a constraint under the node it constrains, but a rig can keep
    the node under a sibling instead, so the stored parent is restored by hand.
    """
    spec = row.structure.get('parent')
    if not spec:
        return node
    resolution = ctx.resolve_node(spec)
    if not resolution.ok or not resolution.path:
        return node
    before = scene.parent(node)
    if before == resolution.path:
        return node
    moved = scene.reparent(node, resolution.path)
    # Revert verifies the recorded after state and puts the before state back,
    # so both sides have to be journalled.
    ctx.journal.record({'op': 'reparent', 'path': moved, 'before': before,
                        'after': resolution.path})
    return moved


def _restore_outputs(scene, row: Row, ctx, node: str) -> None:
    """Reconnect the constraint outputs the source scene had.

    A constraint with no targets cannot be built by the constraint command, so
    its outputs have to be wired by hand; a normal constraint already gets them
    from the command, and a plug that is already driven is left alone.
    """
    for item in row.structure.get('outputs') or []:
        source_plug = node + '.' + str(item.get('source'))
        resolution = ctx.resolve_node(item.get('destination'))
        if not resolution.ok or not resolution.path:
            continue
        destination_plug = resolution.path + '.' + str(item.get('destination_attr'))
        if not scene.has_attr(source_plug) or not scene.has_attr(destination_plug):
            continue
        if scene.src_of(destination_plug):
            continue
        scene.connect(source_plug, destination_plug)
        ctx.journal.record({'op': 'connect', 'source': source_plug,
                            'destination': destination_plug})


# ------------------------------------------------------------------ ik_handle
def _capture_ik_handle(scene, path: str, ctx, kind: str) -> Row:
    info = scene.ik_info(path)
    parent_path = scene.parent(path)
    structure: Dict[str, Any] = {'solver': info['solver'], 'name': _leaf(path),
                                'start': _ref_dict(ctx, info['start']) if info['start'] else None,
                                'end': _ref_dict(ctx, info['end']) if info['end'] else None,
                                'parent': _ref_dict(ctx, parent_path) if parent_path else None,
                                'curve': (_ref_dict(ctx, info['curve'])
                                          if info.get('curve') else None),
                                'effector': info.get('effector') or '',
                                'attrs': info['attrs']}
    if not ctx.contains(path):
        # A handle outside every root is destroyed with the rig it serves, so
        # it is stored by absolute path and has to be recreated by name.
        structure['path'] = scene.long(path) or path
    for candidate in scene.children(path, type='poleVectorConstraint'):
        pole = scene.constraint_info(candidate, 'poleVectorConstraint')
        if pole['targets']:
            target = pole['targets'][0]
            entry: Dict[str, Any] = {'ref': _ref_dict(ctx, target['node']),
                                     'name': _leaf(candidate),
                                     'settings': pole.get('settings') or {}}
            if target.get('weight_source'):
                spec = _plug_spec(ctx, target['weight_source'])
                if spec:
                    entry['weight_source'] = spec
            if target.get('weight') is not None:
                entry['weight'] = target['weight']
            structure['pole_vector'] = entry
        break
    ref = ctx.ref_for(path)
    return Row(id=ctx.row_id('ik_handle', ref), kind='ik_handle', ref=ref,
               structure=structure, source={'tool': 'capture'})


def _under(scene, start: str, end: str) -> bool:
    """True when ``end`` sits under ``start``, or when that cannot be told.

    Maya refuses a chain whose end joint is not under the start joint, and it
    does so by raising, which used to roll a whole run back. Walking the parent
    chain turns that into a reported row. A scene that cannot answer is left to
    Maya rather than blocked on a guess.
    """
    node = end
    seen = set()
    while node and node not in seen:
        seen.add(node)
        try:
            node = scene.parent(node)
        except Exception:
            return True
        if node == start:
            return True
    return False


def _existing_constraint(scene, kind: str, name: str, holders) -> str:
    """The constraint node a previous apply already built for this row.

    Applying a constraint row to a scene that already holds the node would
    build a second one under a numeric suffix, and an orphan constraint drives
    no plug that could stop it. A node of the same type under the stored parent
    or the destination is taken as the node this row builds, so a second apply
    leaves the scene alone.
    """
    if not name:
        return ''
    for holder in holders:
        if not holder:
            continue
        candidate = holder + '|' + name
        if not scene.exists(candidate):
            continue
        try:
            if scene.node_type(candidate) == kind:
                return candidate
        except Exception:
            continue
    return ''


def _existing_handle(scene, structure, row: Row, parent_path: str, start: str) -> str:
    """The handle a previous apply already built for this row, if any.

    Applying a handle row to a scene that already holds it builds a second
    handle and a second end effector, so a handle that already runs from the
    same start joint is reused instead of built again. A run whose start joint
    is not in the scene yet is left alone, because that run is still building
    the chain.
    """
    if not start:
        return ''
    name = structure.get('name') or (row.ref.name if row.ref is not None else '')
    candidates = []
    if name and parent_path:
        candidates.append(parent_path + '|' + name)
    stored = structure.get('path') or ''
    if stored:
        candidates.append(stored)
    leaf = start.rsplit('|', 1)[-1]
    for candidate in candidates:
        if not scene.exists(candidate):
            continue
        try:
            if scene.node_type(candidate) != 'ikHandle':
                continue
            info = scene.ik_info(candidate)
        except Exception:
            continue
        if (info.get('start') or '').rsplit('|', 1)[-1] == leaf:
            return candidate
    return ''


def _ik_precheck(scene, row: Row, ctx) -> Tuple[str, str]:
    structure = row.structure
    paths: Dict[str, str] = {}
    for key in ('start', 'end'):
        if not structure.get(key):
            return BLOCKED, 'ik handle has no {} joint'.format(key)
        resolution = ctx.resolve_node(structure[key])
        if not resolution.ok:
            return resolution.status, '{}: {}'.format(key, resolution.reason)
        paths[key] = resolution.path or ''
    # An empty path means the node is created earlier in this same run, so the
    # chain cannot be walked yet. A start joint that is also the end joint is a
    # real rig setup and is handled at apply time.
    if paths['start'] and paths['end'] and paths['start'] != paths['end']:
        if not _under(scene, paths['start'], paths['end']):
            return BLOCKED, 'end joint is not under the start joint: {}'.format(
                paths['end'])
    if structure.get('parent'):
        resolution = ctx.resolve_node(structure['parent'])
        if not resolution.ok:
            return resolution.status, 'parent: ' + resolution.reason
    if structure.get('pole_vector'):
        resolution = ctx.resolve_node(structure['pole_vector']['ref'])
        if not resolution.ok:
            return resolution.status, 'pole vector: ' + resolution.reason
    if structure.get('curve'):
        resolution = ctx.resolve_node(structure['curve'])
        if not resolution.ok:
            return resolution.status, 'curve: ' + resolution.reason
    return OK, ''


def _ik_apply(scene, row: Row, ctx) -> None:
    structure = row.structure
    start = ctx.resolve_node(structure['start']).path
    end = ctx.resolve_node(structure['end']).path
    parent_path = ctx.resolve_node(structure['parent']).path if structure.get('parent') else None
    name = structure.get('name') or (row.ref.name if row.ref is not None else '')
    curve = ctx.resolve_node(structure['curve']).path if structure.get('curve') else ''
    existing = _existing_handle(scene, structure, row, parent_path or '', start)
    if existing:
        # The handle is already in the scene; building it again would leave a
        # second handle and a second end effector behind. Nothing is created,
        # so nothing is journalled for Revert.
        ctx.remember(row.id, existing)
        return
    created: List[str] = []
    handle = scene.ik_handle(start, end, structure.get('solver') or 'ikRPsolver', name,
                             parent_path, created, curve,
                             structure.get('effector') or '')
    ctx.journal.note_created(handle)
    ctx.journal.record({'op': 'create', 'path': handle, 'type': 'ikHandle',
                        'parent': parent_path or ''})
    for path in created:
        # The effector a degenerate chain needs is ours, so Revert has to
        # remove it too.
        ctx.journal.note_created(path)
        ctx.journal.record({'op': 'create', 'path': path, 'type': 'ikEffector',
                            'parent': end})
    ctx.remember(row.id, handle)
    for attr, value in (structure.get('attrs') or {}).items():
        plug = handle + '.' + attr
        if scene.has_attr(plug):
            scene.set_attr(plug, value)
    pole = structure.get('pole_vector')
    if pole:
        target = ctx.resolve_node(pole['ref']).path
        node = scene.make_constraint('poleVectorConstraint', [target], handle,
                                     name=pole.get('name') or None)
        ctx.journal.note_created(node)
        ctx.journal.record({'op': 'create', 'path': node, 'type': 'poleVectorConstraint',
                            'parent': handle})
        aliases = scene.constraint_aliases(node, 'poleVectorConstraint')
        if aliases:
            if pole.get('weight_source'):
                plug, status, reason = ctx.resolve_plug(pole['weight_source'])
                if status == OK and plug:
                    scene.connect(plug, node + '.' + aliases[0])
                elif pole.get('weight') is not None:
                    ctx.notes.append(
                        'weight source missing for {}: {}; used the stored weight {}'
                        .format(node + '.' + aliases[0], reason, pole['weight']))
                    scene.set_attr(node + '.' + aliases[0], pole['weight'])
                else:
                    raise ValueError('pole vector weight source: ' + reason)
            elif pole.get('weight') is not None:
                scene.set_attr(node + '.' + aliases[0], pole['weight'])
        for attr, value in (pole.get('settings') or {}).items():
            plug = node + '.' + attr
            if scene.has_attr(plug) and not scene.src_of(plug):
                scene.set_attr(plug, value,
                               type='double3' if isinstance(value, (list, tuple)) else None)


def capture(scene, path: str, ctx, kind: str) -> Row:
    """Capture one rig relation row, dispatched on the kind.

    Both handlers used to be called ``capture`` in this module, so the second
    definition replaced the first and every constraint node was captured as an
    IK handle row.
    """
    if kind == 'ik_handle':
        return _capture_ik_handle(scene, path, ctx, kind)
    return _capture_constraint(scene, path, ctx, kind)


# ----------------------------------------------------------------- connection
def precheck(scene, row: Row, ctx) -> Tuple[str, str]:
    if row.kind == 'constraint':
        return _constraint_precheck(scene, row, ctx)
    if row.kind == 'ik_handle':
        return _ik_precheck(scene, row, ctx)
    if row.kind == 'connection':
        source_plug, status, reason = ctx.resolve_plug(row.structure['source'])
        if status != OK:
            return status, 'source: ' + reason
        destination_plug, status, reason = ctx.resolve_plug(row.structure['destination'])
        if status != OK:
            return status, 'destination: ' + reason
        if not source_plug or not destination_plug:
            return OK, 'will be created in this run'
        existing = scene.src_of(destination_plug)
        if existing and scene.same_plug(existing, source_plug):
            return OK, 'already connected'
        if existing:
            return BLOCKED, 'already driven by ' + existing
        return OK, ''
    driver_plug, status, reason = ctx.resolve_plug(row.structure['driver'])
    if status != OK:
        return status, 'driver: ' + reason
    driven_plug, status, reason = ctx.resolve_plug(row.structure['driven'])
    if status != OK:
        return status, 'driven: ' + reason
    if not driver_plug or not driven_plug:
        return OK, 'will be created in this run'
    curve = scene.anim_curve(driven_plug)
    if curve:
        return BLOCKED, 'driven key already exists: ' + curve['node']
    return OK, ''


def apply(scene, row: Row, ctx) -> None:
    if row.kind == 'constraint':
        return _constraint_apply(scene, row, ctx)
    if row.kind == 'ik_handle':
        return _ik_apply(scene, row, ctx)
    if row.kind == 'connection':
        source_plug, _s, reason = ctx.resolve_plug(row.structure['source'])
        if not source_plug:
            raise ValueError('source: ' + reason)
        destination_plug, _s, reason = ctx.resolve_plug(row.structure['destination'])
        if not destination_plug:
            raise ValueError('destination: ' + reason)
        existing = scene.src_of(destination_plug)
        if existing and scene.same_plug(existing, source_plug):
            return
        scene.connect(source_plug, destination_plug)
        ctx.journal.record({'op': 'connect', 'source': source_plug,
                            'destination': destination_plug})
        return
    driver_plug, _s, reason = ctx.resolve_plug(row.structure['driver'])
    if not driver_plug:
        raise ValueError('driver: ' + reason)
    driven_plug, _s, reason = ctx.resolve_plug(row.structure['driven'])
    if not driven_plug:
        raise ValueError('driven: ' + reason)
    scene.driven_key(driver_plug, driven_plug, row.structure.get('keys') or [],
                     row.structure.get('curve_type') or 'animCurveUA',
                     row.structure.get('pre_infinity'),
                     row.structure.get('post_infinity'))
    curve = scene.anim_curve(driven_plug)
    if curve and curve.get('node'):
        ctx.journal.note_created(curve['node'])
        ctx.journal.record({'op': 'create', 'path': curve['node'],
                            'type': curve.get('type', 'animCurve'),
                            'parent': driven_plug.rsplit('.', 1)[0]})
