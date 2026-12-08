"""Scene adapter.

Everything that touches Maya goes through this class, so capture, apply and
revert can be exercised against an in-memory fake (see testing.py).
maya is imported lazily; importing this module outside Maya is safe.
"""
from __future__ import annotations

import re
from contextlib import contextmanager
from typing import Any, Dict, Iterable, List, Optional

CONSTRAINT_TYPES = ('parentConstraint', 'pointConstraint', 'orientConstraint',
                    'scaleConstraint', 'aimConstraint', 'poleVectorConstraint')
CONSTRAINT_OUTPUTS = {'translate': 'constraintTranslate', 'rotate': 'constraintRotate',
                      'scale': 'constraintScale'}
CONSTRAINT_CHANNELS = {'parentConstraint': ('translate', 'rotate'),
                       'pointConstraint': ('translate',),
                       'orientConstraint': ('rotate',),
                       'scaleConstraint': ('scale',),
                       'aimConstraint': ('rotate',),
                       'poleVectorConstraint': ()}
DISPLAY_ATTRS = ('overrideEnabled', 'overrideRGBColors', 'overrideColor',
                 'overrideColorR', 'overrideColorG', 'overrideColorB', 'lineWidth')
TRANSFORM_ATTRS = ('translate', 'rotate', 'scale', 'jointOrient', 'visibility')
# Maya refuses maintainOffset and the skip flags on these constraint types.
MAINTAIN_OFFSET_KINDS = ('parentConstraint', 'pointConstraint', 'orientConstraint',
                         'scaleConstraint', 'aimConstraint')


def _flags(**options: Any) -> Dict[str, Any]:
    """Drop flags whose value is unset.

    maya.cmds refuses a None flag value with "Could not retrieve argument from
    argument list", so an optional flag has to be omitted instead of passed as
    None. Every call that can receive an optional flag goes through this.
    """
    return {key: value for key, value in options.items() if value is not None}


class MayaScene:
    """Thin wrapper over maya.cmds and maya.api.OpenMaya."""

    def __init__(self):
        import maya.cmds as cmds
        import maya.api.OpenMaya as om
        self.cmds = cmds
        self.om = om
        self._effector_renames: List[tuple] = []

    # ---------------------------------------------------------------- queries
    def exists(self, path: str) -> bool:
        return bool(self.cmds.objExists(path))

    def node_type(self, path: str) -> str:
        return self.cmds.nodeType(path)

    def long(self, name: str) -> str:
        found = self.cmds.ls(name, long=True) or []
        return found[0] if len(found) == 1 else ''

    def children(self, path: str, type: Optional[str] = None) -> List[str]:
        return self.cmds.listRelatives(path, children=True, fullPath=True,
                                       **_flags(type=type)) or []

    def descendants(self, root: str, type: Optional[str] = None) -> List[str]:
        return self.cmds.listRelatives(root, allDescendents=True, fullPath=True,
                                       **_flags(type=type)) or []

    def parent(self, path: str) -> Optional[str]:
        return (self.cmds.listRelatives(path, parent=True, fullPath=True) or [None])[0]

    def list_type(self, type: str) -> List[str]:
        return self.cmds.ls(type=type, long=True) or []

    def world_matrix(self, path: str) -> List[float]:
        return list(self.cmds.xform(path, query=True, worldSpace=True, matrix=True))

    def incoming_connections(self, node: str) -> List[tuple]:
        """(source plug, destination plug) for every connection that feeds node.

        The pair order Maya returns is not relied on: each plug is asked which
        side of the connection it is on.
        """
        pairs = self.cmds.listConnections(node, connections=True, plugs=True) or []
        result = []
        for index in range(0, len(pairs) - 1, 2):
            first, second = pairs[index], pairs[index + 1]
            try:
                if self.src_of(second) == first:
                    source, destination = first, second
                elif self.src_of(first) == second:
                    source, destination = second, first
                else:
                    continue
            except Exception:
                # Maya reports plugs that carry no queryable connection.
                continue
            destination_node = destination.rsplit('.', 1)[0]
            if destination_node == node or self.long(destination_node) == node:
                result.append((source, destination))
        return result

    def node_attrs(self, node: str) -> Dict[str, Any]:
        """Scalar, unlocked, undriven attribute values of a node."""
        result: Dict[str, Any] = {}
        for attr in self.cmds.listAttr(node, scalar=True, unlocked=True,
                                       settable=True) or []:
            plug = node + '.' + attr
            if self.src_of(plug):
                continue
            try:
                value = self.get_attr(plug)
            except Exception:
                continue
            if isinstance(value, (list, tuple)):
                continue
            result[attr] = value
        return result

    def upstream_source(self, plug: str) -> str:
        """The real source behind a chain of unit conversion nodes."""
        current = plug
        seen: set = set()
        while current:
            node = current.rsplit('.', 1)[0]
            if node in seen:
                return current
            seen.add(node)
            try:
                node_type = self.node_type(node)
            except Exception:
                return current
            if node_type != 'unitConversion':
                return current
            following = ''
            for attr in ('input', 'inputX'):
                candidate = node + '.' + attr
                if self.has_attr(candidate):
                    following = self.src_of(candidate)
                    if following:
                        break
            if not following:
                return current
            current = following
        return current

    # ------------------------------------------------------------- attributes
    def get_attr(self, plug: str) -> Any:
        value = self.cmds.getAttr(plug)
        if isinstance(value, list) and len(value) == 1 and isinstance(value[0], tuple):
            return list(value[0])
        return value

    # The only type names Maya 2027 accepts from setAttr -type. Everything
    # getAttr -type reports for a scalar ('double', 'doubleLinear',
    # 'doubleAngle', 'long', 'bool', 'enum') is refused as "not the name of a
    # recognized type", so a journal that stored one of those must not pass it
    # back on a revert. A scalar written without the flag works for every
    # scalar type.
    _SET_ATTR_TYPES = frozenset(('double3', 'float3', 'string', 'doubleArray',
                                 'stringArray', 'pointArray', 'matrix'))

    def set_attr(self, plug: str, value: Any, type: Optional[str] = None) -> None:
        if type not in self._SET_ATTR_TYPES:
            type = None
        if isinstance(value, (list, tuple)):
            self.cmds.setAttr(plug, *value, type=type or 'double3')
        elif type:
            self.cmds.setAttr(plug, value, type=type)
        else:
            self.cmds.setAttr(plug, value)

    def attr_type(self, plug: str) -> str:
        return self.cmds.getAttr(plug, type=True)

    def has_attr(self, plug: str) -> bool:
        node, attr = plug.rsplit('.', 1)
        return bool(self.cmds.attributeQuery(attr, node=node, exists=True))

    def remove_attr(self, node: str, attr: str) -> None:
        self.cmds.deleteAttr(node, attribute=attr)

    def is_locked(self, plug: str) -> bool:
        return bool(self.cmds.getAttr(plug, lock=True))

    def set_locked(self, plug: str, locked: bool) -> None:
        self.cmds.setAttr(plug, lock=bool(locked))

    # ------------------------------------------------------------ connections
    def src_of(self, plug: str) -> str:
        return self.cmds.connectionInfo(plug, sourceFromDestination=True) or ''

    def same_plug(self, first: str, second: str) -> bool:
        """True when two plug strings name the same plug.

        Maya answers a connection query with a short name while a stored row
        carries the long path, so a plain string compare reports a connection
        that is already there as "already driven".
        """
        return first == second or self.long_plug(first) == self.long_plug(second)

    def long_plug(self, plug: str) -> str:
        """The long form of a plug.

        A connection query answers with short names, and a journal has to store
        something a later query can compare against.
        """
        if '.' not in plug:
            return self.long(plug) or plug
        node, attr = plug.rsplit('.', 1)
        return (self.long(node) or node) + '.' + attr

    def dsts_of(self, plug: str) -> List[str]:
        return self.cmds.listConnections(plug, source=False, destination=True,
                                         plugs=True) or []

    def connect(self, source: str, destination: str, force: bool = False) -> None:
        self.cmds.connectAttr(source, destination, force=force)

    def disconnect(self, source: str, destination: str) -> None:
        self.cmds.disconnectAttr(source, destination)

    def user_attrs(self, node: str) -> List[Dict[str, Any]]:
        result = []
        for attr in self.cmds.listAttr(node, userDefined=True) or []:
            plug = node + '.' + attr
            if (self.cmds.attributeQuery(attr, node=node, listParent=True)
                    or self.cmds.attributeQuery(attr, node=node, multi=True)):
                result.append({'name': attr, 'type': 'unsupported'})
                continue
            kind = self.cmds.getAttr(plug, type=True)
            item: Dict[str, Any] = {'name': attr, 'type': kind}
            if kind not in ('message', 'matrix', 'fltMatrix'):
                item['value'] = self.get_attr(plug)
            item['keyable'] = bool(self.cmds.getAttr(plug, keyable=True))
            item['locked'] = bool(self.cmds.getAttr(plug, lock=True))
            if kind == 'enum':
                item['enum'] = (self.cmds.attributeQuery(attr, node=node,
                                                         listEnum=True) or [''])[0]
            for flag, exists_flag in (('minimum', 'minExists'), ('maximum', 'maxExists')):
                if self.cmds.attributeQuery(attr, node=node, **{exists_flag: True}):
                    item[flag] = self.cmds.attributeQuery(attr, node=node,
                                                          **{flag: True})[0]
            result.append(item)
        return result

    def add_attr(self, node: str, spec: Dict[str, Any]) -> None:
        kind = spec.get('type')
        name = spec.get('name')
        if kind == 'unsupported':
            raise ValueError('unsupported custom attribute type on ' + node)
        if not name or not kind:
            raise ValueError('custom attribute without a name or type on ' + node)
        if kind == 'enum' and not spec.get('enum'):
            # Maya 2027 does accept an empty enumName, so this is a policy and
            # not a limit: the entry list could not be read, and recreating the
            # attribute without entries would silently change it.
            raise ValueError('enum attribute without values on {}: {}'.format(node, name))
        options: Dict[str, Any] = {'longName': name}
        if kind == 'string':
            options['dataType'] = 'string'
        else:
            options['attributeType'] = kind
            if kind == 'enum':
                options['enumName'] = spec['enum']
            options.update(_flags(minValue=spec.get('minimum'),
                                  maxValue=spec.get('maximum')))
        self.cmds.addAttr(node, **options)
        plug = node + '.' + spec['name']
        if 'value' in spec:
            if kind == 'string':
                self.cmds.setAttr(plug, spec['value'] or '', type='string')
            else:
                self.set_attr(plug, spec['value'])
        self.cmds.setAttr(plug, keyable=bool(spec.get('keyable', False)))
        self.cmds.setAttr(plug, lock=bool(spec.get('locked', False)))

    # ----------------------------------------------------------------- nodes
    def create_node(self, type: str, name: str, parent: Optional[str] = None) -> str:
        node = self.cmds.createNode(type, name=name, **_flags(parent=parent))
        return self.long(node) or node

    def delete(self, paths: Iterable[str]) -> None:
        self.cmds.delete(list(paths))

    def rename(self, path: str, name: str) -> str:
        return self.long(self.cmds.rename(path, name)) or name

    def reparent(self, path: str, parent: Optional[str]) -> str:
        if parent:
            return self.cmds.parent(path, parent, absolute=True)[0]
        return self.cmds.parent(path, world=True)[0]

    def duplicate_parent_only(self, path: str, name: str) -> str:
        copy = self.cmds.duplicate(path, parentOnly=True, inputConnections=False,
                                   name=name)[0]
        return self.long(copy) or copy

    def set_world_matrix(self, path: str, matrix: Iterable[float]) -> None:
        self.cmds.xform(path, worldSpace=True, matrix=list(matrix))

    # ---------------------------------------------------------------- shapes
    def curve_shapes(self, node: str) -> List[Dict[str, Any]]:
        shapes = self.cmds.listRelatives(node, shapes=True, fullPath=True,
                                         noIntermediate=True, type='nurbsCurve') or []
        result = []
        for shape in shapes:
            selection = self.om.MSelectionList()
            selection.add(shape)
            curve = self.om.MFnNurbsCurve(selection.getDagPath(0))
            display = {}
            for attr in DISPLAY_ATTRS:
                plug = shape + '.' + attr
                if self.cmds.objExists(plug):
                    display[attr] = self.get_attr(plug)
            result.append({
                'name': short_name(shape),
                'degree': curve.degree,
                'periodic': curve.form == self.om.MFnNurbsCurve.kPeriodic,
                'closed': curve.form == self.om.MFnNurbsCurve.kClosed,
                'knots': [float(value) for value in curve.knots()],
                'points': [[point.x, point.y, point.z]
                           for point in curve.cvPositions(self.om.MSpace.kObject)],
                'display': display})
        return result

    def create_curve(self, node: str, spec: Dict[str, Any]) -> None:
        temporary = self.cmds.curve(degree=spec['degree'], point=spec['points'],
                                    periodic=bool(spec.get('periodic', False)),
                                    name='rigLayersCurveTemp#',
                                    **_flags(knot=spec.get('knots')))
        try:
            shape = (self.cmds.listRelatives(temporary, shapes=True,
                                             fullPath=True) or [None])[0]
            if not shape:
                raise ValueError('curve shape was not created for ' + node)
            shape = self.cmds.parent(shape, node, shape=True, relative=True)[0]
            if spec.get('name'):
                shape = self.cmds.rename(shape, spec['name'])
            for attr, value in (spec.get('display') or {}).items():
                plug = shape + '.' + attr
                if self.cmds.objExists(plug):
                    self.set_attr(plug, value)
        finally:
            if self.cmds.objExists(temporary):
                self.cmds.delete(temporary)

    def mesh_shapes(self, node: str) -> List[Dict[str, Any]]:
        """Every mesh shape under a transform, with the data to rebuild it.

        Points, polygon connectivity, the UV sets with their assignment, the
        face vertex normals and the vertices whose normals are locked are all
        stored, so a restore is not limited to the vertex positions.
        """
        shapes = self.cmds.listRelatives(node, shapes=True, fullPath=True,
                                         noIntermediate=True, type='mesh') or []
        result = []
        for shape in shapes:
            selection = self.om.MSelectionList()
            selection.add(shape)
            mesh = self.om.MFnMesh(selection.getDagPath(0))
            counts, connects = mesh.getVertices()
            points = mesh.getPoints(self.om.MSpace.kObject)
            uv_sets = []
            for uv_name in mesh.getUVSetNames():
                if hasattr(mesh, 'setCurrentUVSetName'):
                    try:
                        mesh.setCurrentUVSetName(uv_name)
                    except Exception:
                        pass
                u_values, v_values = mesh.getUVs()
                uv_counts, uv_ids = mesh.getAssignedUVs()
                uv_sets.append({'name': uv_name,
                                'u': [float(value) for value in u_values],
                                'v': [float(value) for value in v_values],
                                'counts': [int(value) for value in uv_counts],
                                'ids': [int(value) for value in uv_ids]})
            # getFaceVertexNormals can hand back fewer normals than the mesh
            # has face vertices, so every face vertex is read on its own.
            normals = []
            locked = set()
            for face in range(mesh.numPolygons):
                vertices = [int(value) for value in mesh.getPolygonVertices(face)]
                if mesh.isNormalLocked(face):
                    locked.update(vertices)
                for vertex in vertices:
                    normal = mesh.getFaceVertexNormal(face, vertex, self.om.MSpace.kObject)
                    if hasattr(normal, 'x'):
                        normals.append([normal.x, normal.y, normal.z])
                    else:
                        # This build answers with a plain sequence.
                        normals.append([float(value) for value in normal])
            display = {}
            for attr in DISPLAY_ATTRS:
                plug = shape + '.' + attr
                if self.cmds.objExists(plug):
                    display[attr] = self.get_attr(plug)
            result.append({
                'name': short_name(shape),
                'points': [[point.x, point.y, point.z] for point in points],
                'counts': [int(value) for value in counts],
                'connects': [int(value) for value in connects],
                'uv_sets': uv_sets,
                'normals': normals,
                'locked_vertices': sorted(locked),
                # A fresh mesh is smooth everywhere, so the hard edges have to
                # be stored or the restored normals are vertex averages.
                'smooth_edges': [edge for edge in range(mesh.numEdges)
                                 if mesh.isEdgeSmooth(edge)],
                'shading': (self.cmds.listConnections(shape, type='shadingEngine')
                            or [''])[0],
                'display': display})
        return result

    def create_mesh(self, node: str, spec: Dict[str, Any]) -> str:
        """Build one mesh shape under an existing transform and return its path.

        The shape is created empty and filled from the spec, so the name, the
        UV assignment and the locked normals come back exactly as captured.
        """
        selection = self.om.MSelectionList()
        selection.add(node)
        parent = selection.getDagPath(0).node()
        points = [self.om.MPoint(*point) for point in spec['points']]
        mesh = self.om.MFnMesh()
        # parent has to be a keyword: as a positional argument this build reads
        # it as the uValues of the other create overload.
        shape_object = mesh.create(points, spec['counts'], spec['connects'], parent=parent)
        shape = self.om.MFnDagNode(shape_object).fullPathName()
        try:
            if spec.get('name'):
                shape = self.cmds.rename(shape, spec['name'])
            # The rename leaves the function set pointing at the old path, so the
            # mesh is looked up again before the UVs and normals are written.
            renamed = self.om.MSelectionList()
            renamed.add(shape)
            mesh = self.om.MFnMesh(renamed.getDagPath(0))
            for index, uv in enumerate(spec.get('uv_sets') or []):
                name = uv.get('name') or 'map1'
                if index == 0:
                    if hasattr(mesh, 'setCurrentUVSetName'):
                        try:
                            mesh.setCurrentUVSetName(name)
                        except Exception:
                            pass
                elif hasattr(mesh, 'createUVSet'):
                    try:
                        mesh.createUVSet(name)
                        if hasattr(mesh, 'setCurrentUVSetName'):
                            mesh.setCurrentUVSetName(name)
                    except Exception:
                        continue
                else:
                    continue
                mesh.setUVs(self.om.MFloatArray(uv['u']), self.om.MFloatArray(uv['v']), name)
                mesh.assignUVs(self.om.MIntArray(uv['counts']), self.om.MIntArray(uv['ids']),
                               name)
            smooth_edges = set(spec.get('smooth_edges') or [])
            hard_edges = [edge for edge in range(mesh.numEdges)
                          if edge not in smooth_edges]
            if hard_edges:
                mesh.setEdgeSmoothings(self.om.MIntArray(hard_edges),
                                       [False] * len(hard_edges))
            if smooth_edges:
                mesh.setEdgeSmoothings(self.om.MIntArray(sorted(smooth_edges)),
                                       [True] * len(smooth_edges))
            # Maya computes the normals from the restored geometry and the edge
            # smoothness, which is what the source had: its stored normals are
            # the face normals of the same box. The normals are therefore not
            # written and not locked. lockVertexNormals re-derives every normal
            # on this build and turns the face normals into vertex normals, and
            # setFaceVertexNormal crashes it, so the restored normals stay
            # unlocked. They only differ from the source when a rig edits the
            # mesh later.
            mesh.updateSurface()
            shading = spec.get('shading')
            if shading and self.cmds.objExists(shading):
                self.cmds.sets(shape, edit=True, forceElement=shading)
            for attr, value in (spec.get('display') or {}).items():
                plug = shape + '.' + attr
                if self.cmds.objExists(plug):
                    self.set_attr(plug, value)
        except Exception:
            # A half built shape must not survive: the row that created it is
            # rolled back, and this shape was not journalled yet.
            try:
                if self.cmds.objExists(shape):
                    self.cmds.delete(shape)
            except Exception:
                pass
            raise
        return shape

    def shape_types(self, node: str) -> List[str]:
        shapes = self.cmds.listRelatives(node, shapes=True, fullPath=True,
                                         noIntermediate=True) or []
        return [self.cmds.nodeType(shape) for shape in shapes]

    def shape_attr(self, node: str, shape_type: str, attr: str) -> Any:
        shapes = self.cmds.listRelatives(node, shapes=True, fullPath=True,
                                         noIntermediate=True,
                                         **_flags(type=shape_type)) or []
        if not shapes:
            return None
        plug = shapes[0] + '.' + attr
        return self.get_attr(plug) if self.cmds.objExists(plug) else None

    def set_shape_attr(self, node: str, shape_type: str, attr: str, value: Any) -> None:
        shapes = self.cmds.listRelatives(node, shapes=True, fullPath=True,
                                         noIntermediate=True,
                                         **_flags(type=shape_type)) or []
        if not shapes:
            raise ValueError('no {} shape under {}'.format(shape_type, node))
        self.set_attr(shapes[0] + '.' + attr, value)

    # ------------------------------------------------------------ rig nodes
    def create_effector(self, parent: str, name: str = '') -> str:
        """Create an IK end effector under the given parent."""
        node = self.cmds.createNode('ikEffector',
                                    **_flags(parent=parent or None, name=name or None))
        return self.long(node) or node

    def queue_effector_rename(self, path: str, name: str) -> None:
        """Remember an end effector name to apply once the run is finished.

        Maya names an effector by creation order, so two handles can want each
        other's name; renaming one at a time would hand it a numeric suffix.
        """
        if path and name:
            self._effector_renames.append((path, name))

    def flush_effector_renames(self) -> List[Dict[str, str]]:
        """Apply the queued end effector names in two passes."""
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

    def ik_handle(self, start: str, end: str, solver: str, name: str,
                  parent: Optional[str] = None,
                  created: Optional[List[str]] = None,
                  curve: str = '', effector_name: str = '') -> str:
        """Create an IK handle from the start joint to the end joint.

        A rig can hold a handle whose end joint is the start joint itself, with
        the end effector parented to that joint. Maya refuses to build it when a
        joint is handed to ``endEffector`` in that case: it fails with
        "<start> is not an ancestor of effector<n>", which used to roll a whole
        run back. Creating the effector under the end joint first and passing
        that node reproduces the original setup, and it is also what the source
        scene stores.

        ``start`` and ``end`` must already be resolved long paths, so comparing
        them cannot be fooled by two nodes that share a short name. Nodes made
        besides the handle are appended to ``created`` so the caller can journal
        them for Revert.
        """
        # Maya parents the effector under the joint BEFORE the node handed to
        # endEffector, which is what the source rig stores. A chain whose start
        # and end are the same joint has no such parent, so it needs a real
        # effector under the end joint.
        effector = self.create_effector(end, effector_name) if start == end else ''
        spline = {'createCurve': False, 'parentCurve': False, 'simplifyCurve': False,
                  'snapCurve': False, 'createRootAxis': False} if curve else {}
        try:
            handle = self.cmds.ikHandle(startJoint=start, endEffector=effector or end,
                                        **_flags(solver=solver or None,
                                                 name=name or None,
                                                 curve=curve or None, **spline))[0]
        except Exception:
            if effector:
                self.delete([effector])
            raise
        if created is not None and effector:
            created.append(effector)
        if parent:
            handle = self.cmds.parent(handle, parent, absolute=True)[0]
        if effector_name and not effector:
            # Maya named this effector by creation order; the stored name is
            # applied after the whole run so two handles can swap names.
            made = self.cmds.ikHandle(handle, query=True, endEffector=True) or ''
            if made:
                self.queue_effector_rename(self.long(made) or made, effector_name)
        return self.long(handle) or handle

    def ik_info(self, handle: str) -> Dict[str, Any]:
        solver = self._solver_type(self.cmds.ikHandle(handle, query=True, solver=True) or '')
        effector = self.cmds.ikHandle(handle, query=True, endEffector=True) or ''
        start = self.cmds.ikHandle(handle, query=True, startJoint=True) or ''
        end = ''
        if effector:
            # The effector is parented under the joint BEFORE the end joint, so
            # its parent is not the end joint. The joint that drives the
            # effector's translate is the real end joint.
            ends = self.cmds.listConnections(effector + '.translateX', source=True,
                                             destination=False, type='joint') or []
            if ends:
                end = self.long(ends[0]) or ends[0]
            else:
                end = (self.cmds.listRelatives(effector, parent=True, fullPath=True)
                       or [''])[0]
        attrs = {}
        for attr in ('ikBlend', 'snapEnable', 'sticky', 'priority', 'weight',
                     'rootOnCurve', 'rootTwistMode', 'twist', 'twistType',
                     'dTwistValueType', 'dTwistStart', 'dTwistEnd', 'dTwistRamp',
                     'dTwistRampMult', 'dTwistControlEnable'):
            plug = handle + '.' + attr
            if self.cmds.objExists(plug):
                attrs[attr] = self.get_attr(plug)
        curve_plug = (self.cmds.listConnections(handle + '.inCurve', source=True,
                                                destination=False, plugs=True) or [''])[0]
        curve = ''
        if curve_plug:
            shape = curve_plug.rsplit('.', 1)[0]
            # ikHandle wants the curve transform, not its shape.
            curve = (self.cmds.listRelatives(shape, parent=True, fullPath=True)
                     or [''])[0]
        return {'solver': solver, 'start': self.long(start) or start,
                'end': self.long(end) or end, 'attrs': attrs,
                'curve': curve,
                'effector': effector.rsplit('|', 1)[-1] if effector else ''}

    def _solver_type(self, solver: str) -> str:
        """Resolve a solver query result to a node type ikHandle accepts.

        Maya may return the solver instance name, which can carry a namespace
        or a numeric suffix instead of the node type.
        """
        if not solver:
            return ''
        if self.cmds.objExists(solver):
            try:
                return self.cmds.nodeType(solver)
            except (RuntimeError, TypeError):
                pass
        leaf = solver.rsplit('|', 1)[-1].rsplit(':', 1)[-1]
        return re.sub(r'\d+$', '', leaf)

    def make_constraint(self, kind: str, targets: List[str], destination: str,
                        **options) -> str:
        if kind not in MAINTAIN_OFFSET_KINDS:
            # poleVectorConstraint rejects maintainOffset and the skip flags.
            for flag in ('maintainOffset', 'skip', 'skipTranslate', 'skipRotate'):
                options.pop(flag, None)
        node = getattr(self.cmds, kind)(*(list(targets) + [destination]),
                                        **_flags(**options))[0]
        return self.long(node) or node

    def create_bare_constraint(self, kind: str, name: str,
                               parent: Optional[str]) -> str:
        """A constraint node with no targets, the way an orphan one is stored."""
        node = self.cmds.createNode(kind, **_flags(name=name or None, parent=parent))
        return self.long(node) or node

    # ------------------------------------------------------------ skin clusters
    def skin_clusters(self, node: str) -> List[str]:
        return self.cmds.listConnections(node, source=True, destination=False,
                                         type='skinCluster') or []

    def skin_info(self, cluster: str) -> Dict[str, Any]:
        geometry = self.cmds.skinCluster(cluster, query=True, geometry=True) or []
        influences: List[str] = []
        for index in self.cmds.getAttr(cluster + '.matrix', multiIndices=True) or []:
            found = self.cmds.listConnections('{}.matrix[{}]'.format(cluster, index),
                                              source=True, destination=False) or []
            influences.append(self.long(found[0]) or found[0] if found else '')
        weights = []
        for index in self.cmds.getAttr(cluster + '.weightList', multiIndices=True) or []:
            values = self.cmds.getAttr('{}.weightList[{}].weights'.format(cluster, index))
            weights.append(_flatten_floats(values or []))
        return {'geometry': self.long(geometry[0]) or geometry[0] if geometry else '',
                'influences': influences, 'weights': weights}

    def create_skin_cluster(self, influences: List[str], geometry: str,
                            name: str) -> str:
        node = self.cmds.skinCluster(list(influences), geometry, toSelectedBones=True,
                                     **_flags(name=name or None))[0]
        return self.long(node) or node

    def set_skin_weights(self, cluster: str, weights: List[List[float]]) -> None:
        geometry = (self.cmds.skinCluster(cluster, query=True, geometry=True) or [''])[0]
        influences = self.skin_info(cluster)['influences']
        components = (self.cmds.ls(geometry + '.cv[*]', flatten=True)
                      or self.cmds.ls(geometry + '.vtx[*]', flatten=True) or [])
        for component, row in zip(components, weights):
            pairs = [(name, value) for name, value in zip(influences, row)]
            self.cmds.skinPercent(cluster, component, transformValue=pairs)

    def constraint_destination(self, node: str) -> str:
        """The node a constraint drives, which is not always its parent.

        A rig can keep a constraint node under a sibling of the node it
        constrains, so the destination is read from the constraint outputs.
        """
        for channel in ('constraintTranslate', 'constraintRotate', 'constraintScale'):
            for axis in 'XYZ':
                plug = node + '.' + channel + axis
                if not self.has_attr(plug):
                    continue
                for destination in self.dsts_of(plug):
                    target = destination.rsplit('.', 1)[0]
                    resolved = self.long(target) or target
                    if resolved:
                        return resolved
        return ''

    def constraint_info(self, node: str, kind: str) -> Dict[str, Any]:
        command = getattr(self.cmds, kind)
        targets = command(node, query=True, targetList=True) or []
        aliases = command(node, query=True, weightAliasList=True) or []
        indices = self.cmds.getAttr(node + '.target', multiIndices=True) or []
        info: Dict[str, Any] = {'targets': [], 'axes': {}, 'settings': {}}
        for target, alias, index in zip(targets, aliases, indices):
            weight_plug = node + '.' + alias
            source = self.src_of(weight_plug)
            # The weight is stored even when a source drives it: a layer
            # written by an older build has no row that recreates the source,
            # and without the value the whole constraint would be lost.
            item: Dict[str, Any] = {'node': self.long(target) or target,
                                    'weight_source': source,
                                    'weight': self.get_attr(weight_plug)}
            if kind == 'parentConstraint':
                offsets = {}
                for attr in ('targetOffsetTranslate', 'targetOffsetRotate'):
                    plug = '{}.target[{}].{}'.format(node, index, attr)
                    if self.cmds.objExists(plug):
                        offsets[attr] = self.get_attr(plug)
                if offsets:
                    item['offsets'] = offsets
            info['targets'].append(item)
        for channel in CONSTRAINT_CHANNELS.get(kind, ()):
            enabled = []
            for axis in 'XYZ':
                plug = node + '.' + CONSTRAINT_OUTPUTS[channel] + axis
                if self.cmds.objExists(plug) and self.dsts_of(plug):
                    enabled.append(axis.lower())
            info['axes'][channel] = enabled
        for attr in ('offset', 'interpType', 'restTranslate', 'restRotate', 'restScale',
                     'enableRestPosition', 'aimVector', 'upVector', 'worldUpVector',
                     'worldUpType'):
            plug = node + '.' + attr
            if self.cmds.objExists(plug) and not self.src_of(plug):
                info['settings'][attr] = self.get_attr(plug)
        return info

    def constraint_target_indices(self, node: str) -> List[int]:
        return self.cmds.getAttr(node + '.target', multiIndices=True) or []

    def constraint_aliases(self, node: str, kind: str) -> List[str]:
        return getattr(self.cmds, kind)(node, query=True, weightAliasList=True) or []

    def constraint_weight_plugs(self, node: str, kind: str) -> List[str]:
        """Every target weight plug of a constraint, in target order.

        Empty for a constraint with no target, which is the one kind of
        constraint that has nothing to release.
        """
        return [node + '.' + alias for alias in self.constraint_aliases(node, kind)]

    def constraint_output_links(self, node: str) -> List[tuple]:
        """(constraint output plug, destination plug) for every output in use.

        A constraint drives its destination through leaf outputs such as
        constraintTranslateX, and a rig can leave some of them unconnected. The
        compound outputs carry no connection of their own, so they add nothing
        here. Both ends come back long, because a connection query answers with
        short names.
        """
        result: List[tuple] = []
        for attr in self.cmds.listAttr(node) or []:
            if not attr.startswith('constraint'):
                continue
            plug = node + '.' + attr
            for destination in self.dsts_of(plug):
                pair = (self.long_plug(plug), self.long_plug(destination))
                if pair not in result:
                    result.append(pair)
        return result

    # ------------------------------------------------------------ driven keys
    def driven_key(self, driver: str, driven: str, keys: List[Dict[str, Any]],
                   curve_type: str = 'animCurveUA',
                   pre_infinity: Optional[int] = None,
                   post_infinity: Optional[int] = None) -> None:
        """Rebuild a driven key curve key for key.

        cmds.setDrivenKeyframe reads -value in the driven attribute's UI units,
        so a stored internal value lands on the wrong key. The curve is created
        by hand and keyed through the function set instead, which also lets Maya
        insert the unit conversion node it needs between driver and curve input.
        """
        if not keys:
            return
        node, attr = driven.rsplit('.', 1)
        curve = self.cmds.createNode(
            curve_type or 'animCurveUA',
            name='{}_{}'.format(node.rsplit('|', 1)[-1], attr))
        self.cmds.connectAttr(driver, curve + '.input')
        self.cmds.connectAttr(curve + '.output', driven)
        function_set = self._curve_function_set(curve)
        for key in keys:
            function_set.addKey(float(key['driver_value']), float(key['value']))
        for index, key in enumerate(keys):
            for flag, value in (('inTangentType', key.get('in_tangent')),
                                ('outTangentType', key.get('out_tangent'))):
                if not value or value == 'auto':
                    continue
                try:
                    self.cmds.keyTangent(curve, edit=True, index=index, **{flag: value})
                except Exception:
                    # A tangent type this build does not accept keeps the
                    # default; the key itself is already in place.
                    pass
        for attr_name, value in (('preInfinity', pre_infinity),
                                 ('postInfinity', post_infinity)):
            if value is None:
                continue
            plug = curve + '.' + attr_name
            if self.cmds.objExists(plug):
                self.cmds.setAttr(plug, int(value))

    def anim_curve(self, plug: str) -> Optional[Dict[str, Any]]:
        curves = self.cmds.listConnections(plug, source=True, destination=False,
                                            type='animCurve',
                                            skipConversionNodes=True) or []
        if len(curves) != 1:
            return None
        curve = curves[0]
        keys = self._curve_keys(curve)
        driver = (self.cmds.listConnections(curve + '.input', source=True,
                                           destination=False, plugs=True) or [''])[0]
        pre = self.cmds.getAttr(curve + '.preInfinity') if self.cmds.objExists(
            curve + '.preInfinity') else 0
        post = self.cmds.getAttr(curve + '.postInfinity') if self.cmds.objExists(
            curve + '.postInfinity') else 0
        return {'node': self.long(curve) or curve, 'type': self.cmds.nodeType(curve),
                'driver': driver, 'keys': keys, 'pre_infinity': pre,
                'post_infinity': post}

    def _anim_curve_class(self):
        """The MFnAnimCurve that can read key inputs in this Maya build.

        ``import maya.api.OpenMayaAnim as oma`` binds the attribute on the
        maya.api package before it falls back to sys.modules, and a build that
        aliases that attribute to OpenMaya hands back a module without
        MFnAnimCurve. Every maya module is therefore searched for a class that
        really exposes input(), which is the one thing cmds cannot answer for a
        float input curve.
        """
        import importlib
        import sys
        modules = []
        for name in ('maya.api.OpenMayaAnim', 'maya.OpenMayaAnim',
                     'maya.api', 'maya'):
            try:
                modules.append(importlib.import_module(name))
            except Exception:
                continue
        modules.extend(module for name, module in list(sys.modules.items())
                        if name.startswith('maya') and module is not None)
        for module in modules:
            found = getattr(module, 'MFnAnimCurve', None)
            if found is not None and hasattr(found, 'input'):
                return found
        return None

    def _curve_function_set(self, curve: str):
        """An MFnAnimCurve bound to curve, or a clear error when there is none."""
        function_class = self._anim_curve_class()
        if function_class is None:
            raise RuntimeError(
                'this Maya build exposes no MFnAnimCurve with input(), so the '
                'keys of a driven key cannot be read or written')
        selection = self.om.MSelectionList()
        selection.add(curve)
        return function_class(selection.getDependNode(0))

    def _curve_keys(self, curve: str) -> List[Dict[str, Any]]:
        """Key inputs and values of an anim curve.

        cmds.keyframe answers an empty time list for a float input curve such as
        animCurveUA, which silently turned a driven key into a row with no keys
        at all. The function set reads both sides of every key.
        """
        function_set = self._curve_function_set(curve)
        in_tangents = self.cmds.keyTangent(curve, query=True, inTangentType=True) or []
        out_tangents = self.cmds.keyTangent(curve, query=True, outTangentType=True) or []
        keys = []
        for index in range(function_set.numKeys):
            keys.append({
                'driver_value': float(function_set.input(index)),
                'value': float(function_set.value(index)),
                'in_tangent': in_tangents[index] if index < len(in_tangents) else 'auto',
                'out_tangent': out_tangents[index] if index < len(out_tangents) else 'auto'})
        return keys

    # -------------------------------------------------------------- undo/file
    def begin_undo(self, name: str) -> None:
        self.cmds.undoInfo(openChunk=True, chunkName=name)

    def end_undo(self) -> None:
        self.cmds.undoInfo(closeChunk=True)

    def undo_last(self) -> None:
        self.cmds.undo()

    def save_copy(self, path: str) -> None:
        self.cmds.file(path, force=True, saveCopy=True)

    @contextmanager
    def selection_guard(self):
        yield


def short_name(path: str) -> str:
    return path.rsplit('|', 1)[-1].rsplit(':', 1)[-1]


def _flatten_floats(values) -> List[float]:
    """Maya wraps a weight list in one more list when a point has one influence."""
    result: List[float] = []
    for item in values:
        if isinstance(item, (list, tuple)):
            result.extend(_flatten_floats(item))
        else:
            result.append(float(item))
    return result
