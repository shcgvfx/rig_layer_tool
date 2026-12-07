"""Find the setFaceVertexNormals form this build accepts."""
import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds
import maya.api.OpenMaya as om

print("HAS setNormalIds", hasattr(om.MFnMesh, "setNormalIds"))
print("HAS setNormals", hasattr(om.MFnMesh, "setNormals"))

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
    return grp, om.MFnMesh(sel2.getDagPath(0))


def attempt(label, fn):
    try:
        fn()
        print("FORM", label, "-> ok")
        return True
    except Exception as error:
        print("FORM", label, "-> FAIL", str(error)[:120])
        return False


ids = list(range(8))
vectors = [om.MFloatVector(0.0, 0.0, -1.0) for _ in ids]

grp, mesh = fresh()
attempt("list+MIntArray(list)", lambda: mesh.setFaceVertexNormals(vectors, om.MIntArray(ids), om.MSpace.kObject))

grp, mesh = fresh()
attempt("MFloatVectorArray+MIntArray", lambda: mesh.setFaceVertexNormals(om.MFloatVectorArray(vectors), om.MIntArray(ids), om.MSpace.kObject))

grp, mesh = fresh()
attempt("list+list", lambda: mesh.setFaceVertexNormals(vectors, ids, om.MSpace.kObject))

grp, mesh = fresh()
attempt("kwargs", lambda: mesh.setFaceVertexNormals(normals=vectors, faceVertexIds=om.MIntArray(ids), space=om.MSpace.kObject))

grp, mesh = fresh()
attempt("setNormals+setNormalIds", lambda: (mesh.setNormals(om.MFloatVectorArray(vectors), om.MSpace.kObject),
                                           mesh.setNormalIds(om.MIntArray(ids), om.MIntArray(ids)) if hasattr(mesh, "setNormalIds") else None))
