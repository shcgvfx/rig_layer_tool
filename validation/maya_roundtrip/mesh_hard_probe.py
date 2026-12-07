"""Which call makes a hardened box compute face normals?"""
import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds
import maya.api.OpenMaya as om

print("HAS cleanupEdgeSmoothings", hasattr(om.MFnMesh, "cleanupEdgeSmoothings"))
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
    sel2 = om.MSelectionList()
    sel2.add(shape)
    return shape, om.MFnMesh(sel2.getDagPath(0))


def face_normals(mesh):
    out = []
    for face in range(mesh.numPolygons):
        values = []
        for vertex in mesh.getPolygonVertices(face):
            value = mesh.getFaceVertexNormal(face, int(vertex), om.MSpace.kObject)
            values.append(tuple(round(c, 3) for c in (value.x, value.y, value.z))
                          if hasattr(value, "x") else tuple(round(float(c), 3) for c in value))
        out.append(values)
    return out


shape, mesh = fresh()
print("FRESH smooth", [e for e in range(mesh.numEdges) if mesh.isEdgeSmooth(e)])
print("FRESH normals", face_normals(mesh)[:2])

edges = om.MIntArray(list(range(mesh.numEdges)))
mesh.setEdgeSmoothings(edges, [False] * mesh.numEdges)
mesh.updateSurface()
print("API HARD smooth", [e for e in range(mesh.numEdges) if mesh.isEdgeSmooth(e)])
print("API HARD normals", face_normals(mesh)[:2])

if hasattr(mesh, "cleanupEdgeSmoothings"):
    try:
        mesh.cleanupEdgeSmoothings()
        mesh.updateSurface()
        print("CLEANUP normals", face_normals(mesh)[:2])
    except Exception as error:
        print("CLEANUP FAIL", str(error)[:120])

cmds.polySoftEdge(shape, angle=0, constructionHistory=False)
sel3 = om.MSelectionList()
sel3.add(shape)
mesh2 = om.MFnMesh(sel3.getDagPath(0))
print("POLYSOFTEDGE smooth", [e for e in range(mesh2.numEdges) if mesh2.isEdgeSmooth(e)])
print("POLYSOFTEDGE normals", face_normals(mesh2)[:2])
