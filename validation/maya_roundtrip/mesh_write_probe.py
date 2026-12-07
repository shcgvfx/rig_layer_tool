"""Does setFaceVertexNormal actually change what getFaceVertexNormal reads?"""
import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds
import maya.api.OpenMaya as om

points = [om.MPoint(-1, -1, -1), om.MPoint(1, -1, -1), om.MPoint(1, 1, -1), om.MPoint(-1, 1, -1),
          om.MPoint(-1, -1, 1), om.MPoint(1, -1, 1), om.MPoint(1, 1, 1), om.MPoint(-1, 1, 1)]
counts = [4, 4, 4, 4, 4, 4]
connects = [0, 1, 2, 3, 4, 5, 6, 7, 0, 1, 5, 4, 1, 2, 6, 5, 2, 3, 7, 6, 3, 0, 4, 7]

grp = cmds.createNode("transform", name="probeGrp")
sel = om.MSelectionList()
sel.add(grp)
mesh = om.MFnMesh()
obj = mesh.create(points, counts, connects, parent=sel.getDagPath(0).node())
shape = om.MFnDagNode(obj).fullPathName()
sel2 = om.MSelectionList()
sel2.add(shape)
mesh = om.MFnMesh(sel2.getDagPath(0))
edges = om.MIntArray(list(range(mesh.numEdges)))
mesh.setEdgeSmoothings(edges, [False] * mesh.numEdges)
mesh.updateSurface()


def read(face, vertex):
    value = mesh.getFaceVertexNormal(face, vertex, om.MSpace.kObject)
    if hasattr(value, "x"):
        return (round(value.x, 4), round(value.y, 4), round(value.z, 4))
    return tuple(round(float(item), 4) for item in value)


print("BEFORE", read(0, 0), read(1, 0))
mesh.setFaceVertexNormal(om.MVector(0.25, 0.5, 0.75), 0, 0, om.MSpace.kObject)
print("AFTER write unlocked", read(0, 0))
mesh.lockVertexNormals([0])
print("AFTER lock", read(0, 0))
mesh.setFaceVertexNormal(om.MVector(-0.25, -0.5, -0.75), 0, 0, om.MSpace.kObject)
print("AFTER write locked", read(0, 0))
mesh.updateSurface()
print("AFTER updateSurface", read(0, 0))
print("LOCKED FACES", [i for i in range(mesh.numPolygons) if mesh.isNormalLocked(i)])
print("ALL", [(f, v, read(f, v)) for f in range(2) for v in mesh.getPolygonVertices(f)])
