"""Restore only the mesh shapes into the live scene.

Run through validation/maya_api_exec.py. The tool is reloaded from disk first,
because the live session still holds the module it imported earlier. A backup
of the current scene is written with Export All, which leaves the scene name
and its unsaved state alone, and only the mesh rows are applied so the current
pose is not overwritten. The scene is not saved.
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
BACKUP = r"G:/테스트/_rig_layers_validation/live/backup_before_mesh_restore.ma"
JOURNAL_DIR = r"G:/테스트/_rig_layers_validation/live/journals_mesh_restore"
OUT = r"G:/테스트/_rig_layers_validation/live/mesh_restore_result.json"
GROUPS = ["SKELETON_GRP", "SYSTEM_GRP", "CONTROLS_GRP"]


def snapshot():
    counts, shapes = {}, {}
    for group in GROUPS:
        if not cmds.objExists(group):
            counts[group] = None
            continue
        listed = cmds.listRelatives(group, allDescendents=True, fullPath=True) or []
        counts[group] = len(listed)
        for node in listed:
            if cmds.nodeType(node) != "transform":
                continue
            for kid in cmds.listRelatives(node, shapes=True, fullPath=True) or []:
                if cmds.nodeType(kid) == "mesh":
                    shapes[kid.rsplit("|", 1)[-1]] = (
                        cmds.polyEvaluate(kid, vertex=True),
                        cmds.polyEvaluate(kid, face=True))
    return {"counts": counts, "shapes": shapes,
            "total_nodes": sum(v for v in counts.values() if v),
            "total_shapes": len(shapes)}


def main():
    result = {"scene": cmds.file(query=True, sceneName=True) or "",
              "modified_before": bool(cmds.file(query=True, modified=True))}
    if TOOL not in sys.path:
        sys.path.insert(0, TOOL)
    import rig_layers
    result["banner_before"] = rig_layers.banner()
    result["reload"] = rig_layers.reload_tool()

    try:
        cmds.file(BACKUP, force=True, type="mayaAscii", options="v=0",
                  preserveReferences=True, exportAll=True)
        result["backup"] = {"path": BACKUP, "exists": os.path.exists(BACKUP),
                            "size": os.path.getsize(BACKUP) if os.path.exists(BACKUP) else 0}
    except Exception as error:
        result["backup_error"] = repr(error)
        with open(OUT, "w", encoding="utf-8") as stream:
            json.dump(result, stream, ensure_ascii=False, indent=2)
        return result

    from rig_layers.core import apply as apply_mod, store
    from rig_layers.core.identity import Resolver
    from rig_layers.core.scene import MayaScene
    from rig_layers.ui import registration

    scene = MayaScene()
    before = snapshot()
    result["before"] = before

    imported, import_roots, expected = [], {}, {}
    for path in store.list_layer_files(FOLDER):
        layer = store.read_layer(path)
        add, _conflicts, _unknown = registration.plan_import_roots(
            layer, dict(layer.roots) or store.roots_beside(path), import_roots)
        for key, root_path in add:
            import_roots[key] = root_path
        imported.append(layer)
        for row in layer.rows:
            if row.kind != "mesh":
                continue
            for shape in row.structure.get("shapes") or []:
                expected[shape["name"]] = (len(shape["points"]), len(shape["counts"]))

    resolver = Resolver(scene, import_roots)
    row_ids = set()
    for layer in imported:
        for row in layer.rows:
            if row.kind == "mesh":
                row.pose = True
                row_ids.add(row.id)
    result["mesh_rows"] = len(row_ids)
    result["expected_shapes"] = len(expected)
    if not row_ids:
        result["error"] = "no mesh rows in the export"
        with open(OUT, "w", encoding="utf-8") as stream:
            json.dump(result, stream, ensure_ascii=False, indent=2)
        return result

    options = {"journal_dir": JOURNAL_DIR, "on_error": "skip",
               "create_boundary": True, "create_parents": True}
    report = apply_mod.apply_rows(scene, imported, resolver, row_ids, options)
    result["applied"] = len(report.applied)
    result["skipped"] = [{"id": str(item.get("id", ""))[:160],
                          "reason": str(item.get("reason", ""))[:160]}
                         for item in report.skipped[:20]]
    result["notes"] = [str(note)[:200] for note in report.notes[:20]]
    result["journal_dir"] = JOURNAL_DIR

    after = snapshot()
    result["after"] = after
    result["delta_nodes"] = after["total_nodes"] - before["total_nodes"]
    missing = sorted(set(expected) - set(after["shapes"]))
    extra = sorted(set(after["shapes"]) - set(expected))
    mismatched = sorted(name for name in set(expected) & set(after["shapes"])
                        if expected[name] != after["shapes"][name])
    result["shapes_missing"] = missing[:20]
    result["shapes_extra"] = extra[:20]
    result["shapes_mismatched"] = mismatched[:20]
    result["modified_after"] = bool(cmds.file(query=True, modified=True))
    result["scene_after"] = cmds.file(query=True, sceneName=True) or ""
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    return result


RESULT = main()
