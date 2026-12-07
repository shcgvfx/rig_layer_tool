"""Check the edge smoothness API and what the two odd shapes use."""
import sys

import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds
import maya.api.OpenMaya as om

for name in ("isEdgeSmooth", "setEdgeSmoothings", "numEdges"):
    print("HAS", name, hasattr(om.MFnMesh, name))
print("DOC setEdgeSmoothings:", (getattr(om.MFnMesh, "setEdgeSmoothings").__doc__ or "")[:400])

cmds.file(sys.argv[1], open=True, force=True)
for name in ("seamlessGlobalStroke3Shape", "L_arm_FK_MeshShape1"):
    for shape in cmds.ls(name, long=True) or []:
        sel = om.MSelectionList()
        sel.add(shape)
        mesh = om.MFnMesh(sel.getDagPath(0))
        smooth = [e for e in range(mesh.numEdges) if mesh.isEdgeSmooth(e)]
        print("SHAPE", shape, "edges", mesh.numEdges, "smooth", len(smooth), smooth[:20])
        print("   locked faces", [i for i in range(mesh.numPolygons) if mesh.isNormalLocked(i)])
