"""Save the live scene to the file it was opened from.

Run through validation/maya_api_exec.py. Nothing else in the scene is touched.
"""
import json
import os

import maya.cmds as cmds

OUT = r"G:/테스트/_rig_layers_validation/live/save_result.json"


def main():
    scene = cmds.file(query=True, sceneName=True) or ""
    result = {"scene_before": scene,
              "modified_before": bool(cmds.file(query=True, modified=True)),
              "size_before": os.path.getsize(scene) if os.path.exists(scene) else 0}
    try:
        cmds.file(save=True)
        result["saved"] = True
    except Exception as error:
        result["saved"] = False
        result["error"] = repr(error)
    after = cmds.file(query=True, sceneName=True) or ""
    result["scene_after"] = after
    result["modified_after"] = bool(cmds.file(query=True, modified=True))
    result["size_after"] = os.path.getsize(after) if os.path.exists(after) else 0
    result["mtime_after"] = os.path.getmtime(after) if os.path.exists(after) else 0
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    return result


RESULT = main()
