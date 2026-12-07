"""Can the face normals survive a normal lock?"""
import os
import sys

import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds
import maya.api.OpenMaya as om

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.dirname(os.path.dirname(HERE))
for _p in (TOOL, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from rig_layers.core.scene import MayaScene

cmds.file(sys.argv[1], open=True, force=True)
scene = MayaScene()
parent = "|CHARACTER_RIG_GRP|CONTROLS_GRP|BASE_CONTROL_GRP|M_upchest_FK_placement|M_upchest_FK_offset|M_upchest_FK_ctl|L_arm_ctl_grp|L_arm_IK_FK_switch_placement|L_arm_FK_IK_mesh|L_arm_IK_Mesh"
spec = scene.mesh_shapes(parent)[4]
print("SOURCE", [[round(v, 3) for v in n] for n in spec["normals"]][:8])


def read(shape):
    sel = om.MSelectionList()
    sel.add(shape)
    mesh = om.MFnMesh(sel.getDagPath(0))
    out = []
    for face in range(2):
        values = []
        for vertex in mesh.getPolygonVertices(face):
            value = mesh.getFaceVertexNormal(face, int(vertex), om.MSpace.kObject)
            values.append(tuple(round(c, 3) for c in (value.x, value.y, value.z))
                          if hasattr(value, "x") else tuple(round(float(c), 3) for c in value))
        out.append(values)
    locked = [i for i in range(mesh.numPolygons) if mesh.isNormalLocked(i)]
    return out, locked


def build():
    points = [om.MPoint(*point) for point in spec["points"]]
    sel = om.MSelectionList()
    sel.add(parent)
    mesh = om.MFnMesh()
    obj = mesh.create(points, spec["counts"], spec["connects"], parent=sel.getDagPath(0).node())
    shape = om.MFnDagNode(obj).fullPathName()
    sel2 = om.MSelectionList()
    sel2.add(shape)
    return shape, om.MFnMesh(sel2.getDagPath(0))


def harden(mesh):
    mesh.setEdgeSmoothings(om.MIntArray(list(range(mesh.numEdges))),
                           [False] * mesh.numEdges)


shape, mesh = build()
harden(mesh)
mesh.updateSurface()
mesh.lockVertexNormals(list(range(mesh.numVertices)))
harden(mesh)
mesh.updateSurface()
values, locked = read(shape)
print("LOCK THEN HARDEN", values, "locked", locked)

shape, mesh = build()
harden(mesh)
mesh.updateSurface()
mesh.lockFaceVertexNormals(list(range(mesh.numPolygons)),
                            [int(v) for f in range(mesh.numPolygons)
                             for v in mesh.getPolygonVertices(f)])
values, locked = read(shape)
print("LOCK FACE VERTEX", values, "locked", locked)

shape, mesh = build()
harden(mesh)
mesh.updateSurface()
values, locked = read(shape)
print("NO LOCK", values, "locked", locked)
