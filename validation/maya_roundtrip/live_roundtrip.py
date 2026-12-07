"""Register, export, delete, import and apply inside the live Maya session.

Run through validation/maya_api_exec.py against the MCA Editor API. Mirrors
what the dialog does: one capture per root and tab, one export, then a single
apply_rows call for every layer. Reports positions, wiring and DG counts.
"""
import collections
import os
import shutil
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

# The live session can still hold an older rig_layers in sys.modules, which is
# exactly how a fixed build kept failing here. Drop it before importing.
import rig_layers
print('RELOAD', rig_layers.reload_tool())

from rig_layers.core import apply as apply_mod, capture as capture_mod, store
from rig_layers.core.identity import Resolver
from rig_layers.core.scene import MayaScene
from rig_layers.core.schema import Layer, referenced_root_keys, tab_for_kinds
from rig_layers.ui import registration
from rig_layers.ui.dialog import DEFAULT_KINDS

GROUPS = ['|CHARACTER_RIG_GRP|SKELETON_GRP',
          '|CHARACTER_RIG_GRP|SYSTEM_GRP',
          '|CHARACTER_RIG_GRP|CONTROLS_GRP']
DG_TYPES = ('reverse', 'unitConversion', 'skinCluster', 'dagPose', 'ikHandle',
            'ikEffector', 'parentConstraint', 'pointConstraint', 'orientConstraint',
            'scaleConstraint', 'aimConstraint', 'poleVectorConstraint', 'animCurveUA',
            'multiplyDivide', 'plusMinusAverage')
TOLERANCE = 1e-4
WORK = r'G:/테스트/_rig_layers_validation/live'
FOLDER = os.path.join(WORK, "roll_layers")


def snapshot():
    nodes = {}
    for group in GROUPS:
        if not cmds.objExists(group):
            continue
        nodes[group] = cmds.nodeType(group)
        for node in cmds.listRelatives(group, allDescendents=True, fullPath=True) or []:
            nodes[node] = cmds.nodeType(node)
    matrices = {}
    for node in nodes:
        try:
            matrices[node] = cmds.xform(node, query=True, worldSpace=True, matrix=True)
        except Exception:
            pass
    plugs = set()
    for node in nodes:
        try:
            attrs = cmds.listAttr(node, connectable=True) or []
        except Exception:
            continue
        for attr in attrs:
            plug = node + "." + attr
            try:
                if cmds.objExists(plug) and cmds.connectionInfo(plug, sourceFromDestination=True):
                    plugs.add(plug)
            except Exception:
                continue
    return {"nodes": nodes, "matrix": matrices, "plugs": plugs,
            "dg": {t: len(cmds.ls(type=t) or []) for t in DG_TYPES}}


def report(before, after):
    missing = sorted(set(before["nodes"]) - set(after["nodes"]))
    extra = sorted(set(after["nodes"]) - set(before["nodes"]))
    geometry = [n for n in missing if before["nodes"][n] in ("mesh", "nurbsCurve")]
    other = [n for n in missing if before["nodes"][n] not in ("mesh", "nurbsCurve")]
    typed = [n for n in set(before["nodes"]) & set(after["nodes"])
             if before["nodes"][n] != after["nodes"][n]]
    print("RESULT missing", len(missing), "geometry", len(geometry),
          "other", len(other), "extra", len(extra), "type mismatch", len(typed))
    for node in other[:20]:
        print("   MISSING", node, before["nodes"][node])
    moved = []
    worst = 0.0
    compared = 0
    for node, matrix in before["matrix"].items():
        restored = after["matrix"].get(node)
        if not restored:
            continue
        compared += 1
        diff = max(abs(a - b) for a, b in zip(matrix, restored))
        worst = max(worst, diff)
        if diff > TOLERANCE:
            moved.append((diff, node))
    moved.sort(reverse=True)
    print("RESULT worst matrix diff", worst)
    print("RESULT misplaced", len(moved), "of", compared)
    for diff, node in moved[:15]:
        print("   MOVED", round(diff, 4), node)
    broken = [p for p in before["plugs"]
              if p.rsplit(".", 1)[0] in after["nodes"]
              and not cmds.connectionInfo(p, sourceFromDestination=True)]
    print("RESULT driven plugs before", len(before["plugs"]), "broken after", len(broken))
    for plug in sorted(broken)[:20]:
        print("   UNCONNECTED", plug)
    print("RESULT dg before", before["dg"])
    print("RESULT dg after ", after["dg"])
    print("RESULT dg differences", {t: (before["dg"][t], after["dg"][t])
                                    for t in DG_TYPES if before["dg"][t] != after["dg"][t]})


def main():
    if os.path.isdir(WORK):
        shutil.rmtree(WORK)
    os.makedirs(WORK)
    scene_path = cmds.file(query=True, sceneName=True)
    print("SCENE", scene_path, "modified", cmds.file(query=True, modified=True))
    backup = os.path.join(WORK, "backup_before.ma")
    shutil.copy2(scene_path, backup)
    print("BACKUP", backup, os.path.getsize(backup))

    scene = MayaScene()
    before = snapshot()
    print("BEFORE nodes", len(before["nodes"]), "dg", before["dg"])

    roots = {}
    for path in GROUPS:
        roots[registration.unique_root_key(path, roots)] = path
    resolver = Resolver(scene, roots)
    layers = []
    for key, path in roots.items():
        for tab, kinds in DEFAULT_KINDS.items():
            layer = capture_mod.capture_paths(
                scene, resolver, [path], kinds, registration.selection_layer_id(tab, key),
                tab, key, name_policy={'suffixes': {}}, profile={},
                include_descendants=True)
            if not layer.rows:
                continue
            layer.tab = tab_for_kinds(layer.kinds())
            layers.append(layer)
    print("REGISTERED", [(l.id, l.tab, len(l.rows), l.kinds(), l.kinds_requested)
                         for l in layers])

    for layer in layers:
        export = Layer(id=layer.id, tab=layer.tab, scope=layer.scope,
                       requires=layer.requires, name_policy=layer.name_policy,
                       rows=layer.rows, note=layer.note,
                       kinds_requested=list(layer.kinds_requested))
        export.roots = {k: roots[k] for k in referenced_root_keys(export) if roots.get(k)}
        store.write_layer(FOLDER, export)
        store.update_manifest(FOLDER, export, roots)
    print("EXPORTED", len(store.list_layer_files(FOLDER)), "files")

    cmds.delete(GROUPS)
    print("DELETED dg", {t: len(cmds.ls(type=t) or []) for t in DG_TYPES})

    imported, import_roots = [], {}
    for path in store.list_layer_files(FOLDER):
        layer = store.read_layer(path)
        add, _c, _u = registration.plan_import_roots(
            layer, dict(layer.roots) or store.roots_beside(path), import_roots)
        for key, root_path in add:
            import_roots[key] = root_path
        imported.append(layer)
    resolver = Resolver(scene, import_roots)

    row_ids = set()
    for layer in imported:
        for row in layer.rows:
            row.pose = True
            row_ids.add(row.id)
    options = {"journal_dir": os.path.join(FOLDER, ".rig_layers", "journals"),
               "on_error": "skip", "create_boundary": True, "create_parents": True}
    report_ = apply_mod.apply_rows(scene, imported, resolver, row_ids, options)
    print("APPLIED", len(report_.applied), "skipped", len(report_.skipped))
    for reason, count in collections.Counter(
            item["status"] + " | " + item["reason"][:150]
            for item in report_.skipped).most_common(20):
        print("   SKIP", count, reason)
    for note in report_.notes[:20]:
        print("   NOTE", note[:200])

    after = snapshot()
    report(before, after)
    print("DONE")


main()
