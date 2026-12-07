"""Rebuild one mesh shape and print the before and after data side by side."""
import os
import sys

import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.dirname(os.path.dirname(HERE))
for _p in (TOOL, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from rig_layers.core.scene import MayaScene

cmds.file(sys.argv[1], open=True, force=True)
scene = MayaScene()
parent = "|CHARACTER_RIG_GRP|CONTROLS_GRP|BASE_CONTROL_GRP|M_upchest_FK_placement|M_upchest_FK_offset|M_upchest_FK_ctl|L_arm_ctl_grp|L_arm_IK_FK_switch_placement|L_arm_FK_IK_mesh|L_arm_IK_Mesh"
before = scene.mesh_shapes(parent)
print("BEFORE shapes", len(before))
spec = before[4]
print("SPEC name", spec["name"], "counts", spec["counts"])
print("SPEC connects", spec["connects"])
print("SPEC points", [[round(v, 4) for v in point] for point in spec["points"]])
print("SPEC smooth_edges", spec["smooth_edges"], "locked", spec["locked_vertices"])
print("SPEC normals", [[round(v, 4) for v in n] for n in spec["normals"]][:12])

for shape in cmds.listRelatives(parent, shapes=True, fullPath=True) or []:
    cmds.delete(shape)

path = scene.create_mesh(parent, spec)
print("CREATED", path)
after = scene.mesh_shapes(parent)
new = [item for item in after if item["name"] == spec["name"]][0]
print("AFTER counts", new["counts"])
print("AFTER connects", new["connects"])
print("AFTER points", [[round(v, 4) for v in point] for point in new["points"]])
print("AFTER smooth_edges", new["smooth_edges"], "locked", new["locked_vertices"])
print("AFTER normals", [[round(v, 4) for v in n] for n in new["normals"]][:12])
