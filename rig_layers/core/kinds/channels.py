"""Extra channel state of one node: limits, locks, visibility, rotate order.

A node row owns the pose. This row owns the channel state around it: the
transform limits and whether they are switched on, which plugs are locked, the
visibility, the rotate order and the transform behaviour switches.

Locks are only ever added. A plug the scene already locks stays locked, so this
row never unlocks anything behind the user's back. Revert is the one place that
unlocks, and only the lock this tool added itself.

The rotate order is written before the rotation channels are written back,
because Maya reinterprets rotate and jointOrient when the order changes: the
same channel values under a different order are a different pose.
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from ..schema import MISSING, OK, Row

AXES = 'XYZ'

# Compound parents of the transform limits. Maya refuses setAttr type='bool'
# and a parent compound answers getAttr with a nested sequence, so every value
# is read and written through its three leaf attributes instead.
LIMIT_PARENTS = ('minTransLimit', 'maxTransLimit', 'minRotLimit', 'maxRotLimit',
                 'minScaleLimit', 'maxScaleLimit')
LIMIT_ENABLE_PARENTS = ('minTransLimitEnable', 'maxTransLimitEnable',
                        'minRotLimitEnable', 'maxRotLimitEnable',
                        'minScaleLimitEnable', 'maxScaleLimitEnable')

# Channels a lock can sit on: the parent and every axis child.
LOCK_CHANNELS = ('translate', 'rotate', 'scale', 'jointOrient', 'visibility')

# Channels whose meaning changes with the rotate order.
ORDER_CHANNELS = ('rotate', 'jointOrient')

SWITCH_ATTRS = (('visibility', 'visibility'),
                ('segmentScaleCompensate', 'segment_scale_compensate'),
                ('inheritsTransform', 'inherits_transform'))


def limit_leaves(parent: str) -> List[str]:
    """The three leaf attributes of one limit compound."""
    if parent.endswith('LimitEnable'):
        return [parent.replace('LimitEnable', axis + 'LimitEnable') for axis in AXES]
    return [parent.replace('Limit', axis + 'Limit') for axis in AXES]


def _same(left: Any, right: Any) -> bool:
    if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)):
        if len(left) != len(right):
            return False
        return all(_same(a, b) for a, b in zip(left, right))
    if isinstance(left, bool) or isinstance(right, bool):
        return bool(left) == bool(right)
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return abs(float(left) - float(right)) <= 1e-9
    return left == right


def capture(scene, path: str, ctx, kind: str = 'channels') -> Row:
    """Channel state of one node, as a row of its own."""
    ref = ctx.ref_for(path)
    structure: Dict[str, Any] = {'node_kind': kind}
    if scene.has_attr(path + '.rotateOrder'):
        structure['rotate_order'] = scene.get_attr(path + '.rotateOrder')
    for attr, key in SWITCH_ATTRS:
        plug = path + '.' + attr
        if scene.has_attr(plug):
            structure[key] = scene.get_attr(plug)
    limits: Dict[str, List[Any]] = {}
    for parent in LIMIT_PARENTS + LIMIT_ENABLE_PARENTS:
        leaves = limit_leaves(parent)
        if not all(scene.has_attr(path + '.' + leaf) for leaf in leaves):
            continue
        limits[parent] = [scene.get_attr(path + '.' + leaf) for leaf in leaves]
    if limits:
        structure['limits'] = limits
    locks: Dict[str, bool] = {}
    for channel in LOCK_CHANNELS:
        for name in [channel] + [channel + axis for axis in AXES]:
            plug = path + '.' + name
            if scene.has_attr(plug) and scene.is_locked(plug):
                locks[name] = True
    if locks:
        structure['locks'] = locks
    return Row(id=ctx.row_id('channels', ref), kind='channels', ref=ref,
               structure=structure, source={'tool': 'capture'})


def precheck(scene, row: Row, ctx) -> Tuple[str, str]:
    if row.ref is None:
        return MISSING, 'channels row needs a ref'
    resolution = ctx.resolver.resolve(row.ref)
    if resolution.ok:
        return OK, ''
    if ctx.status_pass and ctx.will_be_created(row.ref.to_dict()):
        return OK, 'will be created in this run'
    return resolution.status, resolution.reason


def _write(scene, ctx, path: str, attr: str, value: Any) -> bool:
    """Write one attribute, journalled. False when it was left alone."""
    plug = path + '.' + attr
    if not scene.has_attr(plug):
        return False
    if scene.src_of(plug):
        ctx.notes.append('{} is driven; {} was not written'.format(plug, attr))
        return False
    if scene.is_locked(plug):
        ctx.notes.append('{} is locked; {} was not written'.format(plug, attr))
        return False
    before = scene.get_attr(plug)
    if _same(before, value):
        return False
    scene.set_attr(plug, value)
    ctx.journal.record({'op': 'attr', 'plug': plug, 'before': before,
                        'after': value, 'before_type': scene.attr_type(plug)})
    return True


def _apply_order(scene, ctx, path: str, structure: Dict[str, Any]) -> None:
    if 'rotate_order' not in structure:
        return
    plug = path + '.rotateOrder'
    if not scene.has_attr(plug):
        return
    wanted = structure['rotate_order']
    before = scene.get_attr(plug)
    if _same(before, wanted):
        return
    if scene.src_of(plug) or scene.is_locked(plug):
        ctx.notes.append('{} is not writable; rotate order kept at {}'.format(plug, before))
        return
    # rotateOrder reinterprets rotate and jointOrient, so the same channel
    # values under a different order are a different pose. They are read, the
    # order is changed, and they are written back, which leaves the node where
    # the layer recorded it without changing either channel.
    snapshot: Dict[str, Any] = {}
    for attr in ORDER_CHANNELS:
        channel = path + '.' + attr
        if (not scene.has_attr(channel) or scene.src_of(channel)
                or scene.is_locked(channel)):
            continue
        snapshot[attr] = scene.get_attr(channel)
    scene.set_attr(plug, wanted)
    ctx.journal.record({'op': 'attr', 'plug': plug, 'before': before, 'after': wanted,
                        'before_type': scene.attr_type(plug)})
    for attr, value in snapshot.items():
        scene.set_attr(path + '.' + attr, value)
    if snapshot:
        ctx.notes.append('{} rotate order {} -> {}; {} was written back so the pose '
                         'stays what the layer stored'.format(
                             path, before, wanted, ' and '.join(sorted(snapshot))))


def _apply_limits(scene, ctx, path: str, limits: Dict[str, Any]) -> None:
    # The ranges first, then the enables: switching an enable on clamps against
    # whatever range is in place at that moment.
    for parent in LIMIT_PARENTS:
        values = limits.get(parent)
        if not isinstance(values, (list, tuple)):
            continue
        for leaf, value in zip(limit_leaves(parent), values):
            _write(scene, ctx, path, leaf, value)
    for parent in LIMIT_ENABLE_PARENTS:
        values = limits.get(parent)
        if not isinstance(values, (list, tuple)):
            continue
        for leaf, value in zip(limit_leaves(parent), values):
            _write(scene, ctx, path, leaf, bool(value))


def _apply_locks(scene, ctx, path: str, locks: Dict[str, Any]) -> None:
    for name in sorted(locks):
        if not locks.get(name):
            continue
        plug = path + '.' + name
        if not scene.has_attr(plug) or scene.is_locked(plug):
            continue
        scene.set_locked(plug, True)
        ctx.journal.record({'op': 'lock', 'plug': plug, 'path': path, 'attr': name})


def apply(scene, row: Row, ctx) -> None:
    if row.ref is None:
        raise ValueError('channels row needs a ref')
    resolution = ctx.resolver.resolve(row.ref)
    if not resolution.ok or not resolution.path:
        raise ValueError('channels row needs the node: '
                         + (resolution.reason or resolution.status))
    path = resolution.path
    ctx.remember(row.id, path)
    structure = row.structure
    if row.pose:
        _apply_order(scene, ctx, path, structure)
        for attr, key in SWITCH_ATTRS:
            if key in structure:
                _write(scene, ctx, path, attr, structure[key])
        _apply_limits(scene, ctx, path, structure.get('limits') or {})
    # Locks are not pose: they change no value, and this row is the only place
    # that records them, so they are applied either way.
    _apply_locks(scene, ctx, path, structure.get('locks') or {})
