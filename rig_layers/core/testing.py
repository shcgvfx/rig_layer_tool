"""In-memory scene used to prove capture, apply and revert without Maya.

It implements the same surface as :class:`MayaScene`. Values are simple
Python objects, so tests can assert on exact state.
"""
from __future__ import annotations

import copy
import sys
import types
from contextlib import contextmanager
from typing import Any, Dict, Iterable, List, Optional


def _split(path: str):
    if '|' not in path:
        return '', path
    return path.rsplit('|', 1)


def _leaf(path: str) -> str:
    return _split(path)[1]


def _default_attrs(type: str):
    """Attributes Maya creates on a fresh node."""
    attrs: Dict[str, Any] = {}
    types: Dict[str, str] = {}
    if type == 'reverse':
        for name in ('inputX', 'inputY', 'inputZ', 'outputX', 'outputY', 'outputZ'):
            attrs[name] = 0.0
            types[name] = 'double'
        return attrs, types
    if type not in ('joint', 'transform'):
        return attrs, types
    for name, default in (('translate', [0.0, 0.0, 0.0]), ('rotate', [0.0, 0.0, 0.0]),
                          ('scale', [1.0, 1.0, 1.0])):
        attrs[name] = list(default)
        types[name] = 'double3'
        for index, axis in enumerate('XYZ'):
            attrs[name + axis] = default[index]
            types[name + axis] = 'double'
    attrs['visibility'] = True
    types['visibility'] = 'bool'
    attrs['rotateOrder'] = 0
    types['rotateOrder'] = 'enum'
    if type == 'joint':
        attrs['jointOrient'] = [0.0, 0.0, 0.0]
        types['jointOrient'] = 'double3'
        for axis in 'XYZ':
            attrs['jointOrient' + axis] = 0.0
            types['jointOrient' + axis] = 'double'
    return attrs, types


class FakeScene:
    def __init__(self):
        self.nodes: Dict[str, Dict[str, Any]] = {}
        self.links: List[List[str]] = []
        self.undo_stack: List[Any] = []
        self.saved_copies: List[str] = []
        self.log: List[str] = []
        self._effector_renames: List[tuple] = []

    # ------------------------------------------------------------- fixtures
    def add(self, path: str, type: str, parent: Optional[str] = None,
            attrs: Optional[Dict[str, Any]] = None,
            types: Optional[Dict[str, str]] = None,
            shapes: Optional[List[Dict[str, Any]]] = None,
            user_attrs: Optional[List[Dict[str, Any]]] = None,
            extra: Optional[Dict[str, Any]] = None) -> str:
        merged_attrs, merged_types = _default_attrs(type)
        merged_attrs.update(dict(attrs or {}))
        merged_types.update(dict(types or {}))
        self.nodes[path] = {'type': type, 'parent': parent, 'attrs': merged_attrs,
                            'types': merged_types, 'locked': set(),
                            'shapes': list(shapes or []),
                            'user_attrs': list(user_attrs or []),
                            'extra': dict(extra or {})}
        return path

    def snapshot(self):
        return copy.deepcopy((self.nodes, self.links))

    def restore(self, snapshot) -> None:
        self.nodes, self.links = copy.deepcopy(snapshot)

    # -------------------------------------------------------------- queries
    def exists(self, path: str) -> bool:
        return path in self.nodes

    def node_type(self, path: str) -> str:
        return self.nodes[path]['type']

    def long(self, name: str) -> str:
        return name if name in self.nodes else ''

    def children(self, path: str, type: Optional[str] = None) -> List[str]:
        return [node for node, data in self.nodes.items()
                if data['parent'] == path and (type is None or data['type'] == type)]

    def descendants(self, root: str, type: Optional[str] = None) -> List[str]:
        result: List[str] = []
        pending = list(self.children(root))
        while pending:
            node = pending.pop(0)
            if type is None or self.nodes[node]['type'] == type:
                result.append(node)
            pending.extend(self.children(node))
        return result

    def parent(self, path: str) -> Optional[str]:
        return self.nodes[path]['parent'] if path in self.nodes else None

    def list_type(self, type: str) -> List[str]:
        return [node for node, data in self.nodes.items() if data['type'] == type]

    def incoming_connections(self, node: str) -> List[tuple]:
        return [(source, destination) for source, destination in self.links
                if destination.rsplit('.', 1)[0] == node]

    def node_attrs(self, node: str) -> Dict[str, Any]:
        return {name: value for name, value in self.nodes[node]['attrs'].items()
                if not isinstance(value, (list, tuple))}

    def upstream_source(self, plug: str) -> str:
        current = plug
        seen: set = set()
        while current:
            node = current.rsplit('.', 1)[0]
            if node in seen or node not in self.nodes:
                return current
            seen.add(node)
            if self.nodes[node]['type'] != 'unitConversion':
                return current
            following = ''
            for attr in ('input', 'inputX'):
                candidate = node + '.' + attr
                if self.has_attr(candidate) and self.src_of(candidate):
                    following = self.src_of(candidate)
                    break
            if not following:
                return current
            current = following
        return current

    def skin_clusters(self, node: str) -> List[str]:
        return [path for path, data in self.nodes.items()
                if data['type'] == 'skinCluster'
                and node in (data['extra'].get('geometry') or [])]

    def skin_info(self, cluster: str) -> Dict[str, Any]:
        extra = self.nodes[cluster]['extra']
        return {'geometry': extra.get('geometry', ''),
                'influences': list(extra.get('influences') or []),
                'weights': copy.deepcopy(extra.get('weights') or [])}

    def create_skin_cluster(self, influences: List[str], geometry: str,
                            name: str) -> str:
        self.add(name, 'skinCluster', None,
                 extra={'geometry': geometry, 'influences': list(influences),
                        'weights': []})
        self.log.append('skinCluster ' + name)
        return name

    def set_skin_weights(self, cluster: str, weights: List[List[float]]) -> None:
        self.nodes[cluster]['extra']['weights'] = copy.deepcopy(weights)

    def create_bare_constraint(self, kind: str, name: str,
                               parent: Optional[str]) -> str:
        path = self.create_node(kind, name, parent)
        self.nodes[path]['extra'] = {'targets': [], 'aliases': [], 'indices': [],
                                     'axes': {}, 'settings': {}, 'destination': parent}
        return path

    def world_matrix(self, path: str) -> List[float]:
        return list(self.nodes[path]['attrs'].get('world', [1.0, 0, 0, 0, 0, 1.0, 0, 0,
                                                             0, 0, 1.0, 0, 0, 0, 0, 1.0]))

    def set_world_matrix(self, path: str, matrix: Iterable[float]) -> None:
        self.nodes[path]['attrs']['world'] = list(matrix)

    # ----------------------------------------------------------- attributes
    def get_attr(self, plug: str) -> Any:
        node, attr = plug.rsplit('.', 1)
        return self.nodes[node]['attrs'].get(attr)

    def set_attr(self, plug: str, value: Any, type: Optional[str] = None) -> None:
        node, attr = plug.rsplit('.', 1)
        self.nodes[node]['attrs'][attr] = value
        if type:
            self.nodes[node]['types'][attr] = type
        self.log.append('attr {} = {!r}'.format(plug, value))

    def attr_type(self, plug: str) -> str:
        node, attr = plug.rsplit('.', 1)
        return self.nodes[node]['types'].get(attr, 'double')

    def has_attr(self, plug: str) -> bool:
        node, attr = plug.rsplit('.', 1)
        if node not in self.nodes:
            return False
        data = self.nodes[node]
        return (attr in data['attrs'] or attr in data['types']
                or any(item['name'] == attr for item in data['user_attrs']))

    def remove_attr(self, node: str, attr: str) -> None:
        data = self.nodes[node]
        data['attrs'].pop(attr, None)
        data['types'].pop(attr, None)
        data['locked'].discard(attr)
        data['user_attrs'] = [item for item in data['user_attrs']
                              if item['name'] != attr]

    def is_locked(self, plug: str) -> bool:
        node, attr = plug.rsplit('.', 1)
        return attr in self.nodes[node]['locked']

    def set_locked(self, plug: str, locked: bool) -> None:
        node, attr = plug.rsplit('.', 1)
        if locked:
            self.nodes[node]['locked'].add(attr)
        else:
            self.nodes[node]['locked'].discard(attr)

    # ------------------------------------------------------------ connections
    def src_of(self, plug: str) -> str:
        for source, destination in self.links:
            if destination == plug:
                return source
        return ''

    def same_plug(self, first: str, second: str) -> bool:
        return first == second or self.long_plug(first) == self.long_plug(second)

    def long_plug(self, plug: str) -> str:
        if '.' not in plug:
            return self.long(plug) or plug
        node, attr = plug.rsplit('.', 1)
        return (self.long(node) or node) + '.' + attr

    def dsts_of(self, plug: str) -> List[str]:
        return [destination for source, destination in self.links if source == plug]

    def connect(self, source: str, destination: str, force: bool = False) -> None:
        if force:
            self.links = [item for item in self.links if item[1] != destination]
        if [source, destination] not in self.links:
            self.links.append([source, destination])
        self.log.append('connect {} -> {}'.format(source, destination))

    def disconnect(self, source: str, destination: str) -> None:
        self.links = [item for item in self.links if item != [source, destination]]
        self.log.append('disconnect {} -> {}'.format(source, destination))

    def user_attrs(self, node: str) -> List[Dict[str, Any]]:
        return copy.deepcopy(self.nodes[node]['user_attrs'])

    def add_attr(self, node: str, spec: Dict[str, Any]) -> None:
        if spec.get('type') == 'unsupported':
            raise ValueError('unsupported custom attribute type on ' + node)
        self.nodes[node]['user_attrs'].append(copy.deepcopy(spec))
        if 'value' in spec:
            self.nodes[node]['attrs'][spec['name']] = spec['value']
        self.nodes[node]['types'][spec['name']] = spec.get('type', 'double')
        if spec.get('locked'):
            self.nodes[node]['locked'].add(spec['name'])

    # ---------------------------------------------------------------- nodes
    def create_node(self, type: str, name: str, parent: Optional[str] = None) -> str:
        path = (parent + '|' + name) if parent else name
        self.add(path, type, parent)
        self.log.append('create {} {}'.format(type, path))
        return path

    def delete(self, paths: Iterable[str]) -> None:
        for path in list(paths):
            victims = [path] + self.descendants(path)
            for node in victims:
                self.nodes.pop(node, None)
            self.links = [item for item in self.links
                          if not any(node in item[0] or node in item[1] for node in victims)]
            self.log.append('delete ' + path)

    def rename(self, path: str, name: str) -> str:
        parent, _old = _split(path)
        new_path = (parent + '|' + name) if parent else name
        data = self.nodes.pop(path)
        self.nodes[new_path] = data
        for node in list(self.nodes):
            if node.startswith(path + '|'):
                self.nodes[new_path + node[len(path):]] = self.nodes.pop(node)
        for item in self.links:
            item[0] = item[0].replace(path, new_path)
            item[1] = item[1].replace(path, new_path)
        self.log.append('rename {} -> {}'.format(path, new_path))
        return new_path

    def reparent(self, path: str, parent: Optional[str]) -> str:
        new_path = (parent + '|' + _leaf(path)) if parent else _leaf(path)
        if new_path == path:
            return path
        data = self.nodes.pop(path)
        data['parent'] = parent
        self.nodes[new_path] = data
        for node in list(self.nodes):
            if node.startswith(path + '|'):
                moved = self.nodes.pop(node)
                old_parent = moved.get('parent') or ''
                if old_parent == path or old_parent.startswith(path + '|'):
                    moved['parent'] = new_path + old_parent[len(path):]
                self.nodes[new_path + node[len(path):]] = moved
        for item in self.links:
            item[0] = item[0].replace(path, new_path)
            item[1] = item[1].replace(path, new_path)
        self.log.append('reparent {} -> {}'.format(new_path, parent))
        return new_path

    def duplicate_parent_only(self, path: str, name: str) -> str:
        parent = self.nodes[path]['parent']
        return self.create_node(self.nodes[path]['type'], name, parent)

    # --------------------------------------------------------------- shapes
    def curve_shapes(self, node: str) -> List[Dict[str, Any]]:
        return copy.deepcopy([shape for shape in self.nodes[node]['shapes']
                              if shape.get('type', 'nurbsCurve') == 'nurbsCurve'])

    def create_curve(self, node: str, spec: Dict[str, Any]) -> None:
        shape = dict(spec)
        shape.setdefault('type', 'nurbsCurve')
        self.nodes[node]['shapes'].append(shape)
        # Maya creates a real shape node, and a skin cluster or a spline IK
        # handle can only be bound to one.
        name = shape.get('name') or (node.rsplit('|', 1)[-1] + 'Shape')
        self.add(node + '|' + name, 'nurbsCurve', node)
        self.log.append('curve on ' + node)

    def mesh_shapes(self, node: str) -> List[Dict[str, Any]]:
        return copy.deepcopy([shape for shape in self.nodes[node]['shapes']
                              if shape.get('type') == 'mesh'])

    def create_mesh(self, node: str, spec: Dict[str, Any]) -> str:
        shape = dict(spec)
        shape.setdefault('type', 'mesh')
        self.nodes[node]['shapes'].append(shape)
        name = shape.get('name') or (node.rsplit('|', 1)[-1] + 'Shape')
        path = node + '|' + name
        self.add(path, 'mesh', node)
        self.log.append('mesh on ' + node)
        return path

    def shape_types(self, node: str) -> List[str]:
        return [shape.get('type', 'nurbsCurve') for shape in self.nodes[node]['shapes']]

    def shape_attr(self, node: str, shape_type: str, attr: str) -> Any:
        for shape in self.nodes[node]['shapes']:
            if shape.get('type', 'nurbsCurve') == shape_type:
                return (shape.get('display') or {}).get(attr)
        return None

    def set_shape_attr(self, node: str, shape_type: str, attr: str, value: Any) -> None:
        for shape in self.nodes[node]['shapes']:
            if shape.get('type', 'nurbsCurve') == shape_type:
                shape.setdefault('display', {})[attr] = value
                return
        raise ValueError('no {} shape under {}'.format(shape_type, node))

    # ------------------------------------------------------------- rig nodes
    def ik_handle(self, start: str, end: str, solver: str, name: str,
                  parent: Optional[str] = None,
                  created: Optional[List[str]] = None,
                  curve: str = '', effector_name: str = '') -> str:
        path = self.create_node('ikHandle', name, parent)
        self.nodes[path]['extra'] = {'solver': solver, 'start': start, 'end': end,
                                     'attrs': {}, 'curve': curve, 'effector': ''}
        if start == end:
            # MayaScene builds a real effector under the end joint for a
            # degenerate chain, because a joint handed to endEffector lands one
            # level up.
            effector = self.create_node('ikEffector', effector_name or 'effector1', end)
            self.nodes[path]['extra']['effector'] = effector.rsplit('|', 1)[-1]
            if created is not None:
                created.append(effector)
        return path

    def queue_effector_rename(self, path: str, name: str) -> None:
        if path and name:
            self._effector_renames.append((path, name))

    def flush_effector_renames(self) -> List[Dict[str, str]]:
        pending = list(self._effector_renames)
        self._effector_renames = []
        staged = []
        for index, (path, name) in enumerate(pending):
            if not self.exists(path):
                continue
            before = path.rsplit('|', 1)[-1]
            staged.append((self.rename(path, '__rigLayersEffector{}'.format(index)),
                           name, before))
        results = []
        for path, name, before in staged:
            results.append({'path': self.rename(path, name), 'before_name': before,
                            'after_name': name})
        return results

    def ik_info(self, handle: str) -> Dict[str, Any]:
        extra = dict(self.nodes[handle]['extra'])
        return {'solver': extra.get('solver', ''), 'start': extra.get('start', ''),
                'end': extra.get('end', ''), 'attrs': dict(extra.get('attrs') or {}),
                'curve': extra.get('curve', ''),
                'effector': extra.get('effector', '')}

    def make_constraint(self, kind: str, targets: List[str], destination: str,
                        **options) -> str:
        if kind not in ('parentConstraint', 'pointConstraint', 'orientConstraint',
                        'scaleConstraint', 'aimConstraint'):
            for flag in ('maintainOffset', 'skip', 'skipTranslate', 'skipRotate'):
                if flag in options:
                    raise ValueError("Invalid flag '{}'".format(flag))
        name = options.get('name') or (destination.rsplit('|', 1)[-1] + '_' + kind)
        # Maya parents the constraint node under the node it constrains.
        path = self.create_node(kind, name, destination)
        self.nodes[path]['extra'] = {'targets': list(targets),
                                     'destination': destination,
                                     'axes': options.get('axes') or {},
                                     'settings': options.get('settings') or {},
                                     'aliases': ['{}_w{}'.format(_leaf(target), index)
                                                 for index, target in enumerate(targets)],
                                     'indices': list(range(len(targets)))}
        return path

    def constraint_destination(self, node: str) -> str:
        extra = self.nodes[node].get('extra') or {}
        destination = extra.get('destination')
        if destination:
            return destination
        for source, destination_plug in self.links:
            if source.rsplit('.', 1)[0] == node and '.constraint' in source:
                return destination_plug.rsplit('.', 1)[0]
        return ''

    def constraint_info(self, node: str, kind: str) -> Dict[str, Any]:
        extra = self.nodes[node]['extra']
        targets = []
        for target, alias, index in zip(extra['targets'], extra['aliases'],
                                        extra['indices']):
            weight_plug = node + '.' + alias
            # The weight is kept next to its source, exactly like the real
            # adapter does, so a layer written without the utility row that
            # creates the source can still be applied.
            item: Dict[str, Any] = {'node': target,
                                    'weight_source': self.src_of(weight_plug),
                                    'weight': self.get_attr(weight_plug)}
            if kind == 'parentConstraint':
                # A compound plug is only read when the double really has it;
                # the real adapter asks Maya the same way before reading.
                offsets = {}
                for attr in ('targetOffsetTranslate', 'targetOffsetRotate'):
                    plug = '{}.target[{}].{}'.format(node, index, attr)
                    if self.has_attr(plug):
                        offsets[attr] = self.get_attr(plug)
                if offsets:
                    item['offsets'] = offsets
            targets.append(item)
        return {'targets': targets, 'axes': dict(extra.get('axes') or {}),
                'settings': dict(extra.get('settings') or {})}

    def constraint_target_indices(self, node: str) -> List[int]:
        return list(self.nodes[node]['extra'].get('indices') or [])

    def constraint_aliases(self, node: str, kind: str) -> List[str]:
        return list(self.nodes[node]['extra'].get('aliases') or [])

    def constraint_weight_plugs(self, node: str, kind: str) -> List[str]:
        return [node + '.' + alias for alias in self.constraint_aliases(node, kind)]

    def constraint_output_links(self, node: str) -> List[tuple]:
        result: List[tuple] = []
        for source, destination in self.links:
            if source.rsplit('.', 1)[0] != node:
                continue
            if not source.rsplit('.', 1)[-1].startswith('constraint'):
                continue
            pair = (self.long_plug(source), self.long_plug(destination))
            if pair not in result:
                result.append(pair)
        return result

    # ---------------------------------------------------------- driven keys
    def driven_key(self, driver: str, driven: str, keys: List[Dict[str, Any]],
                   curve_type: str = 'animCurveUA',
                   pre_infinity: Optional[int] = None,
                   post_infinity: Optional[int] = None) -> None:
        node = driven.rsplit('.', 1)[0]
        curve = node + '_animCurve'
        self.add(curve, curve_type or 'animCurveUA', None,
                 extra={'driver': driver, 'driven': driven,
                        'keys': copy.deepcopy(keys),
                        'pre_infinity': 0 if pre_infinity is None else pre_infinity,
                        'post_infinity': 0 if post_infinity is None else post_infinity})
        self.connect(driver, curve + '.input')
        self.connect(curve + '.output', driven)
        self.log.append('driven key {} -> {}'.format(driver, driven))

    def anim_curve(self, plug: str) -> Optional[Dict[str, Any]]:
        node = plug.rsplit('.', 1)[0]
        curve = node + '_animCurve'
        data = self.nodes.get(curve)
        if not data or data['extra'].get('driven') != plug:
            return None
        return {'node': curve, 'type': data['type'],
                'driver': data['extra'].get('driver', ''),
                'keys': copy.deepcopy(data['extra'].get('keys') or []),
                'pre_infinity': data['extra'].get('pre_infinity', 0),
                'post_infinity': data['extra'].get('post_infinity', 0)}

    # ------------------------------------------------------------- undo/file
    def begin_undo(self, name: str) -> None:
        self.undo_stack.append(self.snapshot())
        self.log.append('begin undo ' + name)

    def end_undo(self) -> None:
        self.log.append('end undo')

    def undo_last(self) -> None:
        if self.undo_stack:
            self.restore(self.undo_stack.pop())
        self.log.append('undo')

    def save_copy(self, path: str) -> None:
        self.saved_copies.append(path)

    @contextmanager
    def selection_guard(self):
        yield


class StrictCmds:
    """maya.cmds stand-in that fails the way Maya does on a None flag.

    FakeScene tolerates any optional argument, so it cannot catch a flag that
    is handed None. Real maya.cmds refuses it with "Could not retrieve
    argument from argument list", which is what this stub reproduces.
    """

    def __init__(self, shapes: Optional[List[str]] = None):
        self.calls: List[Any] = []
        self.shapes: List[str] = list(shapes or [])

    def _record(self, name: str, args, kwargs) -> None:
        for flag, value in kwargs.items():
            if value is None:
                raise TypeError('Could not retrieve argument from argument list: '
                                + str(flag))
        self.calls.append((name, args, dict(kwargs)))

    def __getattr__(self, name: str):
        def command(*args, **kwargs):
            self._record(name, args, kwargs)
            if name.endswith('Constraint'):
                return [str(args[-1]) + '_' + name]
            return None
        return command

    def ls(self, *args, **kwargs):
        self._record('ls', args, kwargs)
        return [args[0]] if args else []

    def listRelatives(self, *args, **kwargs):
        self._record('listRelatives', args, kwargs)
        return list(self.shapes) if kwargs.get('shapes') else []

    def objExists(self, *args, **kwargs):
        self._record('objExists', args, kwargs)
        return True

    def curve(self, *args, **kwargs):
        self._record('curve', args, kwargs)
        return 'rigLayersCurveTemp1'

    def parent(self, *args, **kwargs):
        self._record('parent', args, kwargs)
        return [args[0]]

    def rename(self, *args, **kwargs):
        self._record('rename', args, kwargs)
        return args[-1]

    def createNode(self, *args, **kwargs):
        self._record('createNode', args, kwargs)
        return kwargs.get('name') or 'node1'

    def ikHandle(self, *args, **kwargs):
        self._record('ikHandle', args, kwargs)
        return ['ikHandle1']

    def setAttr(self, *args, **kwargs):
        self._record('setAttr', args, kwargs)
        return None


class _StubSelectionList:
    """Just enough of om.MSelectionList for the driven key rebuild."""

    def __init__(self):
        self._names: List[str] = []

    def add(self, name: str) -> None:
        self._names.append(name)

    def getDependNode(self, index: int) -> str:
        return self._names[index]


class _StubAnimCurve:
    """Just enough of oma.MFnAnimCurve to key a curve the way Maya does.

    The class keeps the same shape as the real function set, because the scene
    adapter looks for a class that exposes input() before it uses one.
    """

    registry: List['_StubAnimCurve'] = []
    seeded: List[tuple] = []
    module: Any = None

    def __init__(self, node: str):
        self.node = node
        module = _StubAnimCurve.module
        seeded = getattr(module, 'seeded_keys', None) if module is not None else None
        self.keys: List[tuple] = list(seeded if seeded is not None
                                      else _StubAnimCurve.seeded)
        _StubAnimCurve.registry.append(self)

    @property
    def numKeys(self) -> int:
        return len(self.keys)

    def input(self, index: int) -> float:
        return self.keys[index][0]

    def value(self, index: int) -> float:
        return self.keys[index][1]

    def addKey(self, driver_value: float, value: float) -> None:
        self.keys.append((driver_value, value))


@contextmanager
def maya_scene_stub(shapes: Optional[List[str]] = None,
                    alias_anim_module: bool = False):
    """Yield a real :class:`MayaScene` wired to :class:`StrictCmds`.

    Used to prove that no optional flag reaches maya.cmds as None.

    ``alias_anim_module`` reproduces a Maya build whose maya.api package
    exposes OpenMayaAnim as an attribute that points at OpenMaya, which makes
    ``import maya.api.OpenMayaAnim as oma`` bind the wrong module.
    """
    from .scene import MayaScene
    names = ('maya', 'maya.cmds', 'maya.api', 'maya.api.OpenMaya',
             'maya.api.OpenMayaAnim')
    saved = {name: sys.modules.get(name) for name in names}
    cmds = StrictCmds(shapes)
    maya_module = types.ModuleType('maya')
    api_module = types.ModuleType('maya.api')
    om_module = types.ModuleType('maya.api.OpenMaya')
    oma_module = types.ModuleType('maya.api.OpenMayaAnim')
    om_module.MSelectionList = _StubSelectionList
    oma_module.curves = _StubAnimCurve.registry = []
    oma_module.seeded_keys = []
    _StubAnimCurve.module = oma_module
    oma_module.MFnAnimCurve = _StubAnimCurve
    maya_module.cmds = cmds
    maya_module.api = api_module
    api_module.OpenMaya = om_module
    api_module.OpenMayaAnim = om_module if alias_anim_module else oma_module
    sys.modules['maya'] = maya_module
    sys.modules['maya.cmds'] = cmds
    sys.modules['maya.api'] = api_module
    sys.modules['maya.api.OpenMaya'] = om_module
    sys.modules['maya.api.OpenMayaAnim'] = oma_module
    try:
        yield MayaScene(), cmds
    finally:
        for name in names:
            if saved[name] is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = saved[name]
