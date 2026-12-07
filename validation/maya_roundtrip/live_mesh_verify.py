"""Compare the mesh shapes in the live scene with the export they came from.

Read only: nothing is created, changed or deleted. Run through
validation/maya_api_exec.py.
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
FOLDER = r"G:/테스트/_rig_layers_validation/mesh_onto_restored/roll_layers"
OUT = r"G:/테스트/_rig_layers_validation/live/mesh_verify_result.json"
GROUPS = ["SKELETON_GRP", "SYSTEM_GRP", "CONTROLS_GRP"]


def main():
    if TOOL not in sys.path:
        sys.path.insert(0, TOOL)
    from rig_layers.core import store
    from rig_layers.core.scene import MayaScene

    scene = MayaScene()
    expected = {}
    for path in store.list_layer_files(FOLDER):
        layer = store.read_layer(path)
        for row in layer.rows:
            if row.kind != "mesh":
                continue
            for shape in row.structure.get("shapes") or []:
                expected[shape["name"]] = shape

    actual = {}
    for group in GROUPS:
        if not cmds.objExists(group):
            continue
        for node in cmds.listRelatives(group, allDescendents=True, fullPath=True) or []:
            if cmds.nodeType(node) != "transform":
                continue
            for shape in scene.mesh_shapes(node):
                actual[shape["name"]] = shape

    result = {"expected": len(expected), "actual": len(actual),
              "missing": sorted(set(expected) - set(actual))[:20],
              "extra": sorted(set(actual) - set(expected))[:20]}
    worst_point = worst_uv = worst_normal = 0.0
    problems, lock_diff, normal_over = [], [], []
    for name in sorted(set(expected) & set(actual)):
        first, second = expected[name], actual[name]
        if first["counts"] != second["counts"] or first["connects"] != second["connects"]:
            problems.append("connectivity: " + name)
        for a, b in zip(first["points"], second["points"]):
            worst_point = max(worst_point, max(abs(x - y) for x, y in zip(a, b)))
        shape_normal = 0.0
        for a, b in zip(first["normals"], second["normals"]):
            shape_normal = max(shape_normal, max(abs(x - y) for x, y in zip(a, b)))
        worst_normal = max(worst_normal, shape_normal)
        if shape_normal > 1e-6:
            normal_over.append((name, round(shape_normal, 8)))
        if [uv["name"] for uv in first["uv_sets"]] != [uv["name"] for uv in second["uv_sets"]]:
            problems.append("uv set names: " + name)
        else:
            for one, two in zip(first["uv_sets"], second["uv_sets"]):
                if one["counts"] != two["counts"] or one["ids"] != two["ids"]:
                    problems.append("uv assignment: " + name)
                for a, b in zip(one["u"], two["u"]):
                    worst_uv = max(worst_uv, abs(a - b))
                for a, b in zip(one["v"], two["v"]):
                    worst_uv = max(worst_uv, abs(a - b))
        if first["shading"] != second["shading"]:
            problems.append("shading: {} ({} -> {})".format(name, first["shading"], second["shading"]))
        if first["locked_vertices"] != second["locked_vertices"]:
            lock_diff.append(name)
    result.update({"worst_point_diff": worst_point, "worst_uv_diff": worst_uv,
                   "worst_normal_diff": worst_normal,
                   "shapes_normal_over_1e_6": normal_over[:20],
                   "shapes_normal_lock_differs": len(lock_diff),
                   "problems": problems[:20]})
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    return result


RESULT = main()
