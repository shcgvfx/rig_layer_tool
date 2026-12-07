"""Why does MayaScene.mesh_shapes come back empty on a real mesh?"""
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
target = "|CHARACTER_RIG_GRP|CONTROLS_GRP|BASE_CONTROL_GRP|M_upchest_FK_placement|M_upchest_FK_offset|M_upchest_FK_ctl|R_arm_ctl_grp|R_arm_IK_FK_switch_placement|R_arm_FK_IK_mesh|R_arm_FK_Mesh"
print("EXISTS", cmds.objExists(target))
print("TYPE", cmds.nodeType(target) if cmds.objExists(target) else "-")
print("RAW shapes", cmds.listRelatives(target, shapes=True, fullPath=True, noIntermediate=True, type="mesh"))
print("RAW shapes no type", cmds.listRelatives(target, shapes=True, fullPath=True, noIntermediate=True))
scene = MayaScene()
try:
    result = scene.mesh_shapes(target)
    print("MESH_SHAPES", len(result), [item["name"] for item in result])
except Exception as error:
    import traceback
    traceback.print_exc()
print("SHAPE_TYPES", scene.shape_types(target))
