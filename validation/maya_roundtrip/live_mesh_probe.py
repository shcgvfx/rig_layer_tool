"""Read the live scene before restoring the mesh shapes.

Run through validation/maya_api_exec.py; the bridge has no __file__ and its
stdout can be lost, so the result is written to a file.
"""
import json
import os
import sys

import maya.cmds as cmds

# The bridge runs this file through exec(), so __file__ is not defined. Take
# RIG_LAYER_TOOL_DIR, or the rig_layers package the session already imported.
TOOL = os.environ.get('RIG_LAYER_TOOL_DIR', '')
if not TOOL:
    try:
        import rig_layers
        TOOL = os.path.dirname(os.path.dirname(os.path.abspath(rig_layers.__file__)))
    except ImportError:
        raise RuntimeError('set RIG_LAYER_TOOL_DIR to the rig_layer_tool folder')
if TOOL not in sys.path:
    sys.path.insert(0, TOOL)

OUT = r"G:/테스트/_rig_layers_validation/live/probe_mesh_restore.json"
GROUPS = ["SKELETON_GRP", "SYSTEM_GRP", "CONTROLS_GRP"]


def main():
    info = {"scene": cmds.file(query=True, sceneName=True) or "",
            "modified": bool(cmds.file(query=True, modified=True))}
    counts, meshes = {}, {}
    for group in GROUPS:
        if not cmds.objExists(group):
            counts[group] = None
            continue
        listed = cmds.listRelatives(group, allDescendents=True, fullPath=True) or []
        counts[group] = len(listed)
        transforms = shapes = 0
        for node in listed:
            if cmds.nodeType(node) != "transform":
                continue
            transforms += 1
            for kid in cmds.listRelatives(node, shapes=True, fullPath=True) or []:
                if cmds.nodeType(kid) == "mesh":
                    shapes += 1
        meshes[group] = {"transforms": transforms, "mesh_shapes": shapes}
    info["counts"] = counts
    info["meshes"] = meshes
    info["total_nodes"] = sum(v for v in counts.values() if v)
    info["total_mesh_shapes"] = sum(v["mesh_shapes"] for v in meshes.values())
    try:
        import rig_layers
        info["rig_layers_file"] = getattr(rig_layers, "__file__", "")
        info["has_ensure_fresh"] = hasattr(rig_layers, "ensure_fresh")
        from rig_layers.core.kinds import rig as rig_mod
        info["has_reuse_guard"] = hasattr(rig_mod, "_existing_constraint")
    except Exception as error:
        info["rig_layers_error"] = repr(error)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as stream:
        json.dump(info, stream, ensure_ascii=False, indent=2)
    return info


RESULT = main()
