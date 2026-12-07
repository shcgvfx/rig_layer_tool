"""Read-only: how do the source boxes map face vertices to normal entries?"""
import sys

import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds
import maya.api.OpenMaya as om

cmds.file(sys.argv[1], open=True, force=True)
for name in ("L_arm_FK_MeshShape1", "L_arm_IK_MeshShape5", "seamlessGlobalStroke3Shape"):
    for shape in cmds.ls(name, long=True) or []:
        sel = om.MSelectionList()
        sel.add(shape)
        mesh = om.MFnMesh(sel.getDagPath(0))
        normals = mesh.getNormals(om.MSpace.kObject)
        counts, ids = mesh.getNormalIds()
        fv = []
        for face in range(mesh.numPolygons):
            for vertex in mesh.getPolygonVertices(face):
                value = mesh.getFaceVertexNormal(face, int(vertex), om.MSpace.kObject)
                if hasattr(value, "x"):
                    fv.append((round(value.x, 3), round(value.y, 3), round(value.z, 3)))
                else:
                    fv.append(tuple(round(float(item), 3) for item in value))
        array = [tuple(round(c, 3) for c in (n.x, n.y, n.z)) if hasattr(n, "x")
                 else tuple(round(float(c), 3) for c in n) for n in normals]
        print("SHAPE", name, "normals", len(array), "ids", list(ids))
        print("   array", array[:8])
        print("   faceVertex", fv[:8])
        print("   smooth edges", [e for e in range(mesh.numEdges) if mesh.isEdgeSmooth(e)])
        print("   locked faces", [i for i in range(mesh.numPolygons) if mesh.isNormalLocked(i)])
