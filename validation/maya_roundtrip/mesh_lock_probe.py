"""Do the rename or the normal lock break the face normals?"""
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
    return out


def build(rename=False, lock=False, shade=False):
    points = [om.MPoint(*point) for point in spec["points"]]
    sel = om.MSelectionList()
    sel.add(parent)
    mesh = om.MFnMesh()
    obj = mesh.create(points, spec["counts"], spec["connects"], parent=sel.getDagPath(0).node())
    shape = om.MFnDagNode(obj).fullPathName()
    if rename:
        shape = cmds.rename(shape, spec["name"])
    sel2 = om.MSelectionList()
    sel2.add(shape)
    mesh = om.MFnMesh(sel2.getDagPath(0))
    mesh.setEdgeSmoothings(om.MIntArray(list(range(mesh.numEdges))),
                           [False] * mesh.numEdges)
    mesh.updateSurface()
    if lock:
        mesh.lockVertexNormals(list(range(mesh.numVertices)))
    if shade:
        cmds.sets(shape, edit=True, forceElement="initialShadingGroup")
    return shape


for label, kwargs in (("plain", {}), ("rename", {"rename": True}),
                      ("lock", {"lock": True}), ("shade", {"shade": True}),
                      ("all", {"rename": True, "lock": True, "shade": True})):
    shape = build(**kwargs)
    print("VARIANT", label, read(shape))
    cmds.delete(shape)
