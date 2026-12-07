"""Find the setEdgeSmoothings form that hardens edges on a fresh box."""
import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds
import maya.api.OpenMaya as om

points = [om.MPoint(-1, -1, -1), om.MPoint(1, -1, -1), om.MPoint(1, 1, -1), om.MPoint(-1, 1, -1),
          om.MPoint(-1, -1, 1), om.MPoint(1, -1, 1), om.MPoint(1, 1, 1), om.MPoint(-1, 1, 1)]
counts = [4, 4, 4, 4, 4, 4]
connects = [0, 1, 2, 3, 4, 5, 6, 7, 0, 1, 5, 4, 1, 2, 6, 5, 2, 3, 7, 6, 3, 0, 4, 7]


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


mesh = fresh()
print("BEFORE smooth edges", [e for e in range(mesh.numEdges) if mesh.isEdgeSmooth(e)])

edges = om.MIntArray(list(range(mesh.numEdges)))

for label, smooths in (("int array zeros", om.MIntArray([0] * mesh.numEdges)),
                       ("bool list", [False] * mesh.numEdges),
                       ("int list", [0] * mesh.numEdges)):
    mesh = fresh()
    try:
        mesh.setEdgeSmoothings(edges, smooths)
        mesh.updateSurface()
        smooth = [e for e in range(mesh.numEdges) if mesh.isEdgeSmooth(e)]
        print("FORM", label, "-> ok, smooth edges", smooth)
    except Exception as error:
        print("FORM", label, "-> FAIL", str(error)[:140])

mesh = fresh()
try:
    mesh.setEdgeSmoothings(edges, False)
    mesh.updateSurface()
    print("FORM scalar False -> ok, smooth edges",
          [e for e in range(mesh.numEdges) if mesh.isEdgeSmooth(e)])
except Exception as error:
    print("FORM scalar False -> FAIL", str(error)[:140])
