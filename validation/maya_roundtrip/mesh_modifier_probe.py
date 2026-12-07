"""Look for a modifier that writes a normal without locking it."""
import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds
import maya.api.OpenMaya as om

names = [n for n in dir(om.MFnMesh) if "ock" in n or "odifier" in n or n.startswith("k")]
print("CONSTANTS", names[:60])

points = [om.MPoint(-1, -1, -1), om.MPoint(1, -1, -1), om.MPoint(1, 1, -1), om.MPoint(-1, 1, -1),
          om.MPoint(-1, -1, 1), om.MPoint(1, -1, 1), om.MPoint(1, 1, 1), om.MPoint(-1, 1, 1)]
counts = [4, 4]
connects = [0, 1, 2, 3, 4, 5, 6, 7]


def fresh():
    grp = cmds.createNode("transform", name="probeGrp")
    sel = om.MSelectionList()
    sel.add(grp)
    mesh = om.MFnMesh()
    obj = mesh.create(points, counts, connects, parent=sel.getDagPath(0).node())
    shape = om.MFnDagNode(obj).fullPathName()
    sel2 = om.MSelectionList()
    sel2.add(shape)
    return om.MFnMesh(sel2.getDagPath(0))


for modifier in (None, getattr(om.MFnMesh, "kNone", None), getattr(om.MFnMesh, "kUnlock", None)):
    if modifier is None and modifier is not None:
        continue
    try:
        mesh = fresh()
        mesh.setFaceVertexNormal(om.MVector(0.0, 0.0, -1.0), 0, 0, om.MSpace.kObject, modifier)
        locked = [i for i in range(mesh.numPolygons) if mesh.isNormalLocked(i)]
        read = mesh.getFaceVertexNormal(0, 0, om.MSpace.kObject)
        print("MODIFIER", modifier, "locked faces", locked, "normal", list(read))
    except Exception as error:
        print("MODIFIER", modifier, "FAIL", str(error)[:140])
