"""Which call recomputes face normals after the edges are hardened?"""
import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds
import maya.api.OpenMaya as om

points = [om.MPoint(-1, -1, -1), om.MPoint(1, -1, -1), om.MPoint(1, 1, -1), om.MPoint(-1, 1, -1),
          om.MPoint(-1, -1, 1), om.MPoint(1, -1, 1), om.MPoint(1, 1, 1), om.MPoint(-1, 1, 1)]
counts = [4, 4, 4, 4, 4, 4]
connects = [0, 1, 3, 2, 2, 3, 5, 4, 4, 5, 7, 6, 6, 7, 1, 0, 1, 7, 5, 3, 6, 0, 2, 4]


def fresh():
    grp = cmds.createNode("transform", name="probeGrp")
    sel = om.MSelectionList()
    sel.add(grp)
    mesh = om.MFnMesh()
    obj = mesh.create(points, counts, connects, parent=sel.getDagPath(0).node())
    shape = om.MFnDagNode(obj).fullPathName()
    return shape


def read(shape):
    sel = om.MSelectionList()
    sel.add(shape)
    mesh = om.MFnMesh(sel.getDagPath(0))
    out = []
    for face in range(min(2, mesh.numPolygons)):
        values = []
        for vertex in mesh.getPolygonVertices(face):
            value = mesh.getFaceVertexNormal(face, int(vertex), om.MSpace.kObject)
            values.append(tuple(round(c, 3) for c in (value.x, value.y, value.z))
                          if hasattr(value, "x") else tuple(round(float(c), 3) for c in value))
        out.append(values)
    return out


def harden(shape):
    sel = om.MSelectionList()
    sel.add(shape)
    mesh = om.MFnMesh(sel.getDagPath(0))
    mesh.setEdgeSmoothings(om.MIntArray(list(range(mesh.numEdges))),
                           [False] * mesh.numEdges)
    return shape


shape = fresh()
harden(shape)
print("HARDEN read", read(shape))
cmds.dgdirty(shape)
print("DGDIRTY read", read(shape))
cmds.refresh(force=True)
print("REFRESH read", read(shape))

shape = fresh()
harden(shape)
cmds.polySoftEdge(shape, angle=0, constructionHistory=False)
cmds.dgdirty(shape)
print("SOFTEDGE+DGDIRTY read", read(shape))

shape = fresh()
harden(shape)
try:
    cmds.polyNormal(shape, perVertexMode=False, constructionHistory=False)
    cmds.dgdirty(shape)
    print("POLYNORMAL read", read(shape))
except Exception as error:
    print("POLYNORMAL FAIL", str(error)[:140])
