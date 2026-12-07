"""Compare the mesh content of the source file with the validation backup."""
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

GROUPS = ["|CHARACTER_RIG_GRP|SKELETON_GRP",
          "|CHARACTER_RIG_GRP|SYSTEM_GRP",
          "|CHARACTER_RIG_GRP|CONTROLS_GRP"]

cmds.file(sys.argv[1], open=True, force=True)
scene = MayaScene()
total_shapes = 0
transforms = 0
for group in GROUPS:
    if not cmds.objExists(group):
        print("MISSING GROUP", group)
        continue
    nodes = cmds.listRelatives(group, allDescendents=True, fullPath=True) or []
    group_transforms = [n for n in nodes if cmds.nodeType(n) == "transform"]
    transforms += len(group_transforms)
    shapes = 0
    for node in group_transforms:
        shapes += len(scene.mesh_shapes(node))
    total_shapes += shapes
    print("GROUP", group, "nodes", len(nodes), "transforms", len(group_transforms),
          "mesh shapes", shapes)
print("TOTAL transforms", transforms, "mesh shapes", total_shapes)
print("TYPE mesh count", len(cmds.ls(type="mesh") or []))
