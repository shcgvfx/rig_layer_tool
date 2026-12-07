"""Re-apply a layer folder that an older build exported, with the current code.

    mayapy.exe stale_import.py <source.ma> <work_dir> <layers_dir>

Reports which rows of the old export still cannot be restored, and compares a
fresh capture against the folder on disk. Nothing outside work_dir is written.
"""
import collections
import os
import shutil
import sys
import time

import maya.standalone
maya.standalone.initialize(name='python')
import maya.cmds as cmds

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.dirname(os.path.dirname(HERE))
for _p in (TOOL, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import roundtrip as rt
from rig_layers.core import apply as apply_mod, capture as capture_mod, store
from rig_layers.core.identity import Resolver
from rig_layers.core.scene import MayaScene
from rig_layers.ui import registration
from rig_layers.ui.dialog import DEFAULT_KINDS

GROUPS = rt.GROUPS
WATCH = ["|CHARACTER_RIG_GRP|SKELETON_GRP|root_drv_jnt|M_pelvis_drv_jnt|L_hip_drv_jnt",
          "|CHARACTER_RIG_GRP|SKELETON_GRP|root_drv_jnt|M_pelvis_drv_jnt|L_hip_drv_jnt|L_knee_drv_jnt",
          "|CHARACTER_RIG_GRP|SKELETON_GRP|root_drv_jnt|M_pelvis_drv_jnt|L_hip_drv_jnt|L_knee_drv_jnt|L_ankle_drv_jnt"]
WATCH_MESH = ["|CHARACTER_RIG_GRP|CONTROLS_GRP|BASE_CONTROL_GRP|M_upchest_FK_placement|M_upchest_FK_offset|M_upchest_FK_ctl|R_arm_ctl_grp|R_arm_IK_FK_switch_placement|R_arm_FK_IK_mesh|R_arm_FK_Mesh",
              "|CHARACTER_RIG_GRP|CONTROLS_GRP|BASE_CONTROL_GRP|M_upchest_FK_placement|M_upchest_FK_offset|M_upchest_FK_ctl|R_arm_ctl_grp|R_arm_IK_FK_switch_placement|R_arm_FK_IK_mesh|R_arm_IK_Mesh"]


def probe(label, paths):
    for path in paths:
        exists = cmds.objExists(path)
        matrix = None
        shapes = []
        if exists:
            try:
                matrix = [round(v, 4) for v in cmds.xform(path, query=True, worldSpace=True, matrix=True)]
            except Exception as error:
                matrix = "xform failed: " + str(error)
            shapes = cmds.listRelatives(path, shapes=True, fullPath=True) or []
        print("PROBE", label, path.rsplit("|", 1)[-1], "exists", exists,
              "shapes", len(shapes), "matrix", matrix)


def fresh_capture(scene, roots):
    resolver = Resolver(scene, roots)
    layers = []
    for key, root_path in roots.items():
        for tab, kinds in DEFAULT_KINDS.items():
            layer = capture_mod.capture_paths(
                scene, resolver, [root_path], kinds,
                registration.selection_layer_id(tab, key), tab, key,
                name_policy={'suffixes': {}}, profile={},
                include_descendants=True)
            if layer.rows:
                layers.append(layer)
    return layers


def main():
    source, work, layers_dir = sys.argv[1], sys.argv[2], sys.argv[3]
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work)
    copy = os.path.join(work, "scene_copy.ma")
    shutil.copy2(source, copy)
    cmds.file(copy, open=True, force=True)
    scene = MayaScene()

    roots = {}
    for path in GROUPS:
        roots[registration.unique_root_key(path, roots)] = path

    fresh = fresh_capture(scene, roots)
    print("=== FRESH CAPTURE with the code on disk")
    for layer in fresh:
        print("FRESH", layer.id, "tab", layer.tab, "rows", len(layer.rows),
              "kinds", layer.kinds())

    print("=== FOLDER ON DISK")
    try:
        manifest = store.read_manifest(layers_dir)
        for item in manifest.layers:
            print("DISK", item.get("id"), "tab", item.get("tab"),
                  "rows", item.get("rows"), "kinds", item.get("kinds"))
    except Exception as error:
        print("DISK manifest unreadable:", error)

    probe("before", WATCH)
    probe("before", WATCH_MESH)

    cmds.delete(GROUPS)

    imported, import_roots = [], {}
    for path in store.list_layer_files(layers_dir):
        layer = store.read_layer(path)
        add, conflicts, unknown = registration.plan_import_roots(
            layer, dict(layer.roots) or store.roots_beside(path), import_roots)
        for key, root_path in add:
            import_roots[key] = root_path
        imported.append(layer)
    print("=== IMPORTED", [(l.id, l.tab, len(l.rows)) for l in imported])
    resolver = Resolver(scene, import_roots)

    all_skipped = []
    for stage in (1, 2, 3, 4):
        stage_layers = [l for l in imported if l.tab == stage]
        if not stage_layers:
            print("STAGE", stage, "no layers")
            continue
        row_ids = set()
        for layer in stage_layers:
            for row in layer.rows:
                row.pose = True
                row_ids.add(row.id)
        options = {"journal_dir": os.path.join(work, "journals"),
                   "on_error": "skip", "create_boundary": True, "create_parents": True}
        started = time.time()
        report_ = apply_mod.apply_rows(scene, stage_layers, resolver, row_ids, options)
        print("STAGE", stage, "applied", len(report_.applied), "skipped",
              len(report_.skipped), "seconds", round(time.time() - started, 1))
        for item in report_.skipped:
            all_skipped.append(item)
        reasons = collections.Counter(item["status"] + " | " + item["reason"][:140]
                                      for item in report_.skipped)
        for reason, count in reasons.most_common(20):
            print("   SKIP", count, reason)

    print("=== TOTAL applied/skipped", sum(1 for _ in all_skipped), "skipped rows")
    for item in all_skipped:
        print("   ROW", item.get("status"), "|", str(item.get("row", ""))[:160],
              "|", item["reason"][:120].replace("\n", " "))

    probe("after", WATCH)
    probe("after", WATCH_MESH)

    # Second pass: a fresh export whose utility and connection rows were
    # dropped, which is the shape an older build produced, but carrying the
    # weights the current capture stores. Every constraint has to survive on
    # its stored weight instead of being lost with the joints it positions.
    cmds.file(copy, open=True, force=True)
    scene = MayaScene()
    roots = {}
    for path in GROUPS:
        roots[registration.unique_root_key(path, roots)] = path
    layers = fresh_capture(scene, roots)
    for layer in layers:
        layer.rows = [row for row in layer.rows
                      if row.kind not in ('utility', 'connection')]
    print("=== NOUTILITY layers", [(l.id, l.tab, len(l.rows)) for l in layers])
    cmds.delete(GROUPS)
    resolver = Resolver(scene, roots)
    dropped = []
    for stage in (1, 2, 3, 4):
        stage_layers = [l for l in layers if l.tab == stage]
        if not stage_layers:
            continue
        row_ids = set()
        for layer in stage_layers:
            for row in layer.rows:
                row.pose = True
                row_ids.add(row.id)
        options = {"journal_dir": os.path.join(work, "journals2"),
                   "on_error": "skip", "create_boundary": True, "create_parents": True}
        report_ = apply_mod.apply_rows(scene, stage_layers, resolver, row_ids, options)
        print("NOUTILITY STAGE", stage, "applied", len(report_.applied),
              "skipped", len(report_.skipped))
        dropped.extend(report_.skipped)
        for note in report_.notes[:20]:
            print("   NOTE", note[:220])
    print("=== NOUTILITY total skipped", len(dropped))
    for item in dropped[:20]:
        print("   ROW", item.get("status"), "|", str(item.get("id", ""))[:150],
              "|", item["reason"][:120].replace("\n", " "))
    probe("noutility", WATCH)
    print("DONE")


if __name__ == '__main__':
    main()
