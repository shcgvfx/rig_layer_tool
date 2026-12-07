"""Print the MFnMesh normal API docs and inspect the two odd shapes."""
import sys

import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds
import maya.api.OpenMaya as om

print("DOC setFaceVertexNormals:", (om.MFnMesh.setFaceVertexNormals.__doc__ or "")[:700])
print("DOC setNormals:", (om.MFnMesh.setNormals.__doc__ or "")[:500])
print("DOC getNormalIds:", (om.MFnMesh.getNormalIds.__doc__ or "")[:300])

cmds.file(sys.argv[1], open=True, force=True)
for name in ("seamlessGlobalStroke3Shape", "seamlessGlobalStroke8Shape"):
    found = cmds.ls(name, long=True) or []
    for shape in found:
        sel = om.MSelectionList()
        sel.add(shape)
        mesh = om.MFnMesh(sel.getDagPath(0))
        counts, connects = mesh.getVertices()
        normals = mesh.getNormals(om.MSpace.kObject)
        face_vertex_normals = mesh.getFaceVertexNormals(om.MSpace.kObject)
        normal_counts, normal_ids = mesh.getNormalIds()
        print("SHAPE", shape)
        print("   verts", mesh.numVertices, "polys", mesh.numPolygons,
              "counts", list(counts))
        print("   normals", len(normals), "faceVertexNormals", len(face_vertex_normals))
        print("   normalIds len", len(normal_ids), "ids", list(normal_ids)[:30])
        print("   locked faces", [i for i in range(mesh.numPolygons) if mesh.isNormalLocked(i)])
        print("   uv sets", list(mesh.getUVSetNames()), "numUVs", mesh.numUVs())
