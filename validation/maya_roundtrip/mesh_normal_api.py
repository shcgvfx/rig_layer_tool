"""Confirm the singular normal API and that it round trips on a box."""
import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds
import maya.api.OpenMaya as om

for name in ("setFaceVertexNormal", "getFaceVertexNormal", "getNormals", "getNormalIds"):
    print("HAS", name, hasattr(om.MFnMesh, name))
print("DOC setFaceVertexNormal:", (om.MFnMesh.setFaceVertexNormal.__doc__ or "")[:300])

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

face_ids, vertex_ids = [], []
for face in range(mesh.numPolygons):
    for vertex in mesh.getPolygonVertices(face):
        face_ids.append(face)
        vertex_ids.append(vertex)
wanted = [om.MFloatVector(float(i % 3), float(i % 2), -1.0) for i in range(len(face_ids))]
mesh.setFaceVertexNormal(wanted, om.MIntArray(face_ids), om.MIntArray(vertex_ids), om.MSpace.kObject)
mesh.updateSurface()

normals = mesh.getNormals(om.MSpace.kObject)
normal_counts, normal_ids = mesh.getNormalIds()
print("FACE VERTICES", len(face_ids), "NORMALS", len(normals), "IDS", len(normal_ids))
restored = [normals[normal_ids[i]] for i in range(len(normal_ids))]
worst = 0.0
for a, b in zip(wanted, restored):
    worst = max(worst, abs(a.x - b.x), abs(a.y - b.y), abs(a.z - b.z))
print("WORST DIFF", worst)
print("LOCKED FACES", [i for i in range(mesh.numPolygons) if mesh.isNormalLocked(i)])
print("FACEVERTEXNORMALS", len(mesh.getFaceVertexNormals(om.MSpace.kObject)))
