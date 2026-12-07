"""Find the MFnMesh.create form this build accepts, then exercise every step."""
import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds
import maya.api.OpenMaya as om

points = [om.MPoint(-1, -1, -1), om.MPoint(1, -1, -1), om.MPoint(1, 1, -1), om.MPoint(-1, 1, -1),
          om.MPoint(-1, -1, 1), om.MPoint(1, -1, 1), om.MPoint(1, 1, 1), om.MPoint(-1, 1, 1)]
counts = [4, 4]
connects = [0, 1, 2, 3, 4, 5, 6, 7]

parent_transform = cmds.createNode("transform", name="probeGrp")
selection = om.MSelectionList()
selection.add(parent_transform)
parent = selection.getDagPath(0).node()

mesh = None
shape = ""

def attempt(label, fn):
    global mesh, shape
    try:
        result = fn()
        print("STEP", label, "-> ok", "" if result is None else str(result)[:80])
        return result
    except Exception as error:
        print("STEP", label, "-> FAIL", str(error)[:160])
        return None

def create_with_keyword():
    global mesh, shape
    mesh = om.MFnMesh()
    obj = mesh.create(points, counts, connects, parent=parent)
    shape = om.MFnDagNode(obj).fullPathName()
    return shape

def create_then_parent():
    global mesh, shape
    mesh = om.MFnMesh()
    obj = mesh.create(points, counts, connects)
    temp = om.MFnDagNode(obj).fullPathName()
    shape = cmds.parent(temp, parent_transform, shape=True, relative=True)[0]
    mesh = om.MFnMesh(om.MSelectionList().add(shape) or None) if False else mesh
    return shape

if attempt("create parent keyword", create_with_keyword) is None:
    attempt("create then parent", create_then_parent)

print("SHAPE", shape)
if shape:
    selection2 = om.MSelectionList()
    selection2.add(shape)
    mesh = om.MFnMesh(selection2.getDagPath(0))
    attempt("setUVs arrays", lambda: mesh.setUVs(om.MFloatArray([0.0, 1.0]), om.MFloatArray([0.0, 1.0]), "map1"))
    attempt("setUVs no set", lambda: mesh.setUVs(om.MFloatArray([0.0, 1.0]), om.MFloatArray([0.0, 1.0])))
    attempt("assignUVs", lambda: mesh.assignUVs(om.MIntArray([4, 4]), om.MIntArray([0, 1, 0, 1, 0, 1, 0, 1]), "map1"))
    attempt("setFaceVertexNormals", lambda: mesh.setFaceVertexNormals(
        [om.MFloatVector(0, 0, -1)] * 8, list(range(8)), om.MSpace.kObject))
    attempt("lockVertexNormals", lambda: mesh.lockVertexNormals([0, 1, 2, 3]))
    attempt("updateSurface", lambda: mesh.updateSurface())
    print("UV SETS", mesh.getUVSetNames(), "NUM UVS", mesh.numUVs())
    print("LOCKED", [mesh.isNormalLocked(i) for i in range(mesh.numPolygons)])
