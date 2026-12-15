"""Scene to layer capture. Never mutates the scene.

A stage captures only the kinds its tab owns, but it still has to see every
node under its roots: a connection or a driven key is found by scanning the
plugs of nodes the stage does not capture itself. Nodes that live outside every
root and only exist to serve the captured ones are captured as utility rows,
because deleting a rig group deletes them too.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Tuple

from . import kinds
from .kinds import Context
from .kinds.nodes import NODE_KINDS, classify
from .kinds.utility import SKIP_TYPES as UTILITY_SKIP_TYPES
from .schema import LEGACY_KINDS, Layer, Row
from .scene import CONSTRAINT_TYPES

# A source of one of these types is created by the row that owns it, so a
# connection row would only duplicate it or block on a node that does not exist
# yet.
SKIP_CONNECTION_TYPES = CONSTRAINT_TYPES + (
    'ikHandle', 'ikEffector', 'skinCluster', 'dagPose', 'objectSet',
    'shadingEngine', 'animCurveUA', 'animCurveUL', 'animCurveUU', 'animCurveUT',
    'animCurveTA', 'animCurveTL')


def candidate_plugs(scene, path: str) -> List[str]:
    plugs: List[str] = []
    for attr in ('translate', 'rotate', 'scale', 'jointOrient', 'visibility',
                 'rotateOrder'):
        plug = path + '.' + attr
        if scene.has_attr(plug):
            plugs.append(plug)
        for axis in 'XYZ':
            axis_plug = path + '.' + attr + axis
            if scene.has_attr(axis_plug):
                plugs.append(axis_plug)
    for spec in scene.user_attrs(path):
        plug = path + '.' + spec['name']
        if scene.has_attr(plug):
            plugs.append(plug)
    return plugs


# Destination attributes Maya manages itself. Reconnecting one of these by
# hand would fight the hierarchy instead of restoring it.
IMPLICIT_DEST_ATTRS = frozenset((
    'matrix', 'worldMatrix', 'parentMatrix', 'xformMatrix', 'inverseMatrix',
    'instObjGroups', 'dagSetMembers', 'message', 'bindPose', 'objectGroups',
    'publishedNodeInfo', 'nodeState', 'isHistoricallyInteresting', 'binMembership',
    'objectColorRGB', 'wireColorRGB', 'drawOverride', 'ghosting', 'template',
    'viewMode', 'blackBox', 'isCollapsed', 'intermediateObject', 'useObjectColor',
    'overrideColor', 'overrideEnabled', 'overrideRGBColors', 'overrideShading',
    'localPosition', 'localScale', 'worldPosition', 'worldScale', 'caching',
    'nodeVersion', 'containerType', 'iconName', 'viewName', 'viewLabel'))


def _implicit_destination(plug: str) -> bool:
    attr = plug.rsplit('.', 1)[-1]
    return attr in IMPLICIT_DEST_ATTRS or attr.split('[', 1)[0] in IMPLICIT_DEST_ATTRS


def _inside_root(resolver, path: str) -> bool:
    return any(path == root or path.startswith(root + '|')
               for root in resolver.roots.values())


def _ref_label(spec: Any) -> str:
    """Stable label for a ref dict or a boundary path spec."""
    if isinstance(spec, dict):
        if spec.get('path'):
            return str(spec['path'])
        return str(spec.get('rel') or spec.get('name') or '')
    return str(getattr(spec, 'rel', '') or getattr(spec, 'name', '') or '')


def _connection_id(source_spec, source_attr: str, destination_spec,
                   destination_attr: str) -> str:
    return 'connection:{}|{}->{}|{}'.format(_ref_label(source_spec), source_attr,
                                            _ref_label(destination_spec),
                                            destination_attr)


def _utility_closure(scene, resolver, universe: Iterable[str],
                     skipped: List[str]) -> List[str]:
    """Dependency nodes outside every root that the captured nodes read.

    The walk follows incoming connections only, so it cannot leave the set of
    nodes the rig actually uses. Nodes another row kind owns, and nodes Maya
    rebuilds by itself, are left out.
    """
    found: List[str] = []
    seen: set = set()
    queued: set = set()
    pending: List[str] = list(universe)
    while pending:
        path = pending.pop(0)
        if path in seen:
            continue
        seen.add(path)
        try:
            pairs = scene.incoming_connections(path)
        except Exception as error:
            skipped.append('{}: {}'.format(path, error))
            continue
        for source_plug, _destination in pairs:
            source_path = source_plug.rsplit('.', 1)[0]
            if source_path in queued or source_path in seen:
                continue
            if not scene.exists(source_path):
                continue
            queued.add(source_path)
            if _inside_root(resolver, source_path):
                continue
            try:
                node_type = scene.node_type(source_path)
            except Exception:
                continue
            if node_type in UTILITY_SKIP_TYPES:
                continue
            found.append(source_path)
            pending.append(source_path)
    return found


def _outside_ik_handles(scene, resolver, root_paths: set) -> List[str]:
    """IK handles outside every root whose chain starts inside this capture.

    Only the start joint decides ownership: a handle belongs to the layer that
    holds the chain it drives, so registering three roots captures it once.
    """
    found: List[str] = []
    for handle in scene.list_type('ikHandle'):
        if _inside_root(resolver, handle):
            continue
        try:
            info = scene.ik_info(handle)
        except Exception:
            continue
        start = info.get('start') or ''
        if start and any(start == root or start.startswith(root + '|')
                         for root in root_paths):
            found.append(handle)
    return found


def _capture_groups(scene, resolver, wanted, groups, layer_id: str, tab: int,
                    scope: str, name_policy, profile) -> Layer:
    """Capture rows from prepared path groups.

    groups holds (root_key, node_paths, rig_paths) tuples. node_paths feed the
    node kinds, rig_paths feed constraints and IK handles.
    """
    ctx = Context(scene=scene, resolver=resolver, profile=dict(profile or {}),
                  layer_id=layer_id, root_key=scope or '')
    rows: List[Row] = []
    captured: Dict[str, str] = {}
    parent_paths: Dict[str, str] = {}
    node_paths: List[str] = []
    skipped: List[str] = []

    def guarded(label: str, function):
        """One unsupported node must not abort the whole scan."""
        try:
            return function()
        except Exception as error:
            skipped.append('{}: {}'.format(label, error))
            return None

    universe: List[str] = []
    for _root_key, node_targets, _rig_targets in groups:
        for path in node_targets:
            if path not in universe:
                universe.append(path)

    for root_key, node_targets, _rig_targets in groups:
        ctx.root_key = root_key
        for path in node_targets:
            kind = classify(scene, path)
            if kind is None or kind not in wanted or kind not in NODE_KINDS:
                continue
            row = guarded(path, lambda p=path, k=kind: kinds.handler(k).capture(
                scene, p, ctx, k))
            if row is None:
                continue
            rows.append(row)
            captured[path] = row.id
            parent_paths[row.id] = scene.parent(path) or ''
            node_paths.append(path)

    for row in rows:
        row.parent = captured.get(parent_paths.get(row.id, ''))

    inside = set(universe)
    root_paths: set = set()
    for root_key, _node_targets, _rig_targets in groups:
        try:
            root_paths.add(resolver.root_path(root_key))
        except KeyError:
            continue
    handles: set = set()
    if 'ik_handle' in wanted or 'constraint' in wanted:
        # A pole vector constraint under an IK handle belongs to the handle
        # row, so the handles have to be known even when the layer captures
        # only the constraints. Without this a constraint-only layer would
        # capture the pole vector a second time.
        for _root_key, _node_targets, rig_targets in groups:
            for path in rig_targets:
                if scene.node_type(path) == 'ikHandle':
                    handles.add(path)
        handles.update(_outside_ik_handles(scene, resolver, root_paths))

    for root_key, _node_targets, rig_targets in groups:
        ctx.root_key = root_key
        for path in rig_targets:
            node_type = scene.node_type(path)
            if node_type in CONSTRAINT_TYPES and 'constraint' in wanted:
                if node_type == 'poleVectorConstraint' and scene.parent(path) in handles:
                    # The handle row owns its pole vector constraint.
                    continue
                row = guarded(path, lambda p=path: kinds.handler('constraint').capture(
                    scene, p, ctx, 'constraint'))
            elif node_type == 'ikHandle' and 'ik_handle' in wanted:
                row = guarded(path, lambda p=path: kinds.handler('ik_handle').capture(
                    scene, p, ctx, 'ik_handle'))
            else:
                row = None
            if row is not None:
                rows.append(row)
                captured[path] = row.id

    if 'ik_handle' in wanted:
        for path in _outside_ik_handles(scene, resolver, root_paths):
            if path in captured:
                continue
            row = guarded(path, lambda p=path: kinds.handler('ik_handle').capture(
                scene, p, ctx, 'ik_handle'))
            if row is not None:
                rows.append(row)
                captured[path] = row.id

    utility_paths: List[str] = []
    if 'utility' in wanted or 'connection' in wanted or 'driven_key' in wanted:
        # The dependency nodes outside every root are walked even when this
        # layer captures no utility row of its own: a connection into such a
        # node is only found by scanning its plugs, and the connections layer
        # does not ask for the utility kind.
        utility_paths = _utility_closure(scene, resolver, universe, skipped)
    if 'utility' in wanted:
        for path in utility_paths:
            row = guarded(path, lambda p=path: kinds.handler('utility').capture(
                scene, p, ctx, 'utility'))
            if row is not None:
                rows.append(row)
                captured[path] = row.id

    if 'skin' in wanted:
        seen_clusters: set = set()
        for path in universe:
            try:
                clusters = scene.skin_clusters(path)
            except Exception as error:
                skipped.append('{}: {}'.format(path, error))
                continue
            for cluster in clusters:
                if cluster in seen_clusters:
                    continue
                seen_clusters.add(cluster)
                row = guarded(cluster, lambda p=cluster: kinds.handler('skin').capture(
                    scene, p, ctx, 'skin'))
                if row is not None:
                    rows.append(row)
                    captured[cluster] = row.id

    if 'connection' in wanted or 'driven_key' in wanted:
        utility_set = set(utility_paths)
        scan_paths = [path for path in universe
                      if classify(scene, path) in NODE_KINDS]
        seen_rows: set = set()
        for path in scan_paths + utility_paths:
            try:
                pairs = scene.incoming_connections(path)
            except Exception as error:
                skipped.append('{}: {}'.format(path, error))
                continue
            for source_plug, destination_plug in pairs:
                if _implicit_destination(destination_plug):
                    continue
                if not source_plug or '.' not in source_plug:
                    continue
                source_path = source_plug.rsplit('.', 1)[0]
                if not scene.exists(source_path):
                    continue
                if 'connection' in wanted and scene.node_type(
                        source_path) not in SKIP_CONNECTION_TYPES:
                    source_spec = ctx.ref_spec(source_path)
                    destination_spec = ctx.ref_spec(path)
                    source_attr = source_plug.rsplit('.', 1)[1]
                    destination_attr = destination_plug.rsplit('.', 1)[1]
                    row = Row(
                        id=_connection_id(source_spec, source_attr, destination_spec,
                                          destination_attr),
                        kind='connection',
                        structure={'source': {'ref': source_spec, 'attr': source_attr},
                                   'destination': {'ref': destination_spec,
                                                   'attr': destination_attr}},
                        source={'tool': 'capture'})
                    if row.id not in seen_rows:
                        seen_rows.add(row.id)
                        rows.append(row)
                if 'driven_key' in wanted and path not in utility_set:
                    curve = guarded(destination_plug,
                                    lambda p=destination_plug: scene.anim_curve(p))
                    if not curve or not curve.get('driver'):
                        continue
                    # The driver can sit behind a unit conversion node that Maya
                    # inserts again when the driven key is rebuilt.
                    driver_plug = scene.upstream_source(curve['driver']) or curve['driver']
                    driver_spec = _plug_spec(ctx, driver_plug)
                    if not driver_spec:
                        continue
                    driven_spec = ctx.ref_spec(path)
                    row = Row(
                        id='driven_key:{}.{}'.format(_ref_label(driven_spec),
                                                     destination_plug.rsplit('.', 1)[1]),
                        kind='driven_key',
                        structure={'driver': driver_spec,
                                   'driven': {'ref': driven_spec,
                                              'attr': destination_plug.rsplit('.', 1)[1]},
                                   'curve_type': curve.get('type', ''),
                                   'keys': curve.get('keys') or [],
                                   'pre_infinity': curve.get('pre_infinity'),
                                   'post_infinity': curve.get('post_infinity')},
                        source={'tool': 'capture'})
                    if row.id not in seen_rows:
                        seen_rows.add(row.id)
                        rows.append(row)

    if 'channels' in wanted:
        # The channel state of every captured node, as rows of their own. They
        # come last so a layer lists the pose rows first and the state around
        # them after.
        seen_channels: set = set()
        for root_key, node_targets, _rig_targets in groups:
            ctx.root_key = root_key
            for path in node_targets:
                if path in seen_channels:
                    # A selection can list a parent and its child, so the same
                    # node can arrive twice. Two rows with one id would make the
                    # layer file fail to load.
                    continue
                kind = classify(scene, path)
                if kind is None or kind not in NODE_KINDS:
                    continue
                if kind in LEGACY_KINDS:
                    # Mesh rows are not captured any more, so the channel state
                    # of a mesh would describe a node no row creates. Every
                    # other node kind is kept: the channel layer captures the
                    # state of the nodes the other layers of the set build.
                    continue
                seen_channels.add(path)
                row = guarded(path, lambda p=path, k=kind: kinds.handler('channels').capture(
                    scene, p, ctx, k))
                if row is not None:
                    rows.append(row)

    note = ''
    if skipped:
        note = 'skipped {} item(s) during capture: {}'.format(
            len(skipped), '; '.join(skipped[:20]))
    return Layer(id=layer_id, tab=tab, scope=scope, requires=[],
                 name_policy=dict(name_policy or {}), rows=rows, note=note,
                 kinds_requested=sorted(wanted))


def capture_layer(scene, resolver, root_keys: Iterable[str], kinds_wanted: Iterable[str],
                  layer_id: str, tab: int, scope: str = '',
                  name_policy: Optional[Dict[str, Any]] = None,
                  profile: Optional[Dict[str, Any]] = None) -> Layer:
    """Capture every configured root with all of its descendants."""
    groups: List[Tuple[str, List[str], List[str]]] = []
    for key in root_keys:
        try:
            root = resolver.root_path(key)
        except KeyError:
            continue
        if not scene.exists(root):
            continue
        descendants = scene.descendants(root)
        groups.append((key, [root] + descendants, descendants))
    return _capture_groups(scene, resolver, set(kinds_wanted), groups, layer_id, tab,
                           scope, name_policy, profile)


def _root_key_for(resolver, path: str, scope: str) -> str:
    """Root key for one captured path.

    The group root key must never be left empty: a ref built without a root
    cannot be resolved at apply time, so the row would come back blocked with
    "ref.root must be a non-empty string".
    """
    best_key, best_length = '', -1
    for key, root in resolver.roots.items():
        if path == root or path.startswith(root + '|'):
            if len(root) > best_length:
                best_key, best_length = key, len(root)
    if best_key:
        return best_key
    return scope if scope in resolver.roots else ''


def capture_paths(scene, resolver, paths: Iterable[str], kinds_wanted: Iterable[str],
                  layer_id: str, tab: int, scope: str = '',
                  name_policy: Optional[Dict[str, Any]] = None,
                  profile: Optional[Dict[str, Any]] = None,
                  include_descendants: bool = True) -> Layer:
    """Capture an explicit selection, for example the Outliner selection.

    Every path must sit inside a configured root, otherwise its ref cannot be
    resolved at apply time.
    """
    groups: List[Tuple[str, List[str], List[str]]] = []
    for path in paths:
        if not path or not scene.exists(path):
            continue
        targets = [path] + (scene.descendants(path) if include_descendants else [])
        groups.append((_root_key_for(resolver, path, scope), targets, targets))
    return _capture_groups(scene, resolver, set(kinds_wanted), groups, layer_id, tab,
                           scope, name_policy, profile)


def _plug_spec(ctx, plug: str) -> Optional[Dict[str, Any]]:
    if not plug or '.' not in plug:
        return None
    path, attr = plug.rsplit('.', 1)
    if not ctx.scene.exists(path):
        return None
    return {'ref': ctx.ref_spec(path), 'attr': attr}
