"""Apply only the mesh rows of an export onto a scene that already has the groups.

    mayapy.exe mesh_only_apply.py <backup_with_meshes.ma> <target_without_meshes.ma> <work_dir>

A full apply onto an already restored scene duplicates constraints and ik
effectors, so the mesh rows are applied on their own. This proves that path
adds the shapes and nothing else.
"""
import os
import shutil
import sys

import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.dirname(os.path.dirname(HERE))
for _p in (TOOL, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import roundtrip as rt
from mesh_onto_restored import export_layers
from mesh_roundtrip import compare, mesh_inventory
from rig_layers.core import apply as apply_mod, store
from rig_layers.core.identity import Resolver
from rig_layers.core.scene import MayaScene
from rig_layers.ui import registration

GROUPS = rt.GROUPS


def names():
    found = {}
    for group in GROUPS:
        if not cmds.objExists(group):
            continue
        for node in cmds.listRelatives(group, allDescendents=True, fullPath=True) or []:
            found[node] = cmds.nodeType(node)
    return found


def main():
    backup, target, work = sys.argv[1], sys.argv[2], sys.argv[3]
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work)

    cmds.file(backup, open=True, force=True)
    scene = MayaScene()
    reference_meshes = mesh_inventory(scene)
    reference = names()
    folder = os.path.join(work, "roll_layers")
    export_layers(folder)

    copy = os.path.join(work, "target_copy.ma")
    shutil.copy2(target, copy)
    cmds.file(copy, open=True, force=True)
    scene = MayaScene()
    before = names()

    imported, import_roots = [], {}
    for path in store.list_layer_files(folder):
        layer = store.read_layer(path)
        add, _conflicts, _unknown = registration.plan_import_roots(
            layer, dict(layer.roots) or store.roots_beside(path), import_roots)
        for key, root_path in add:
            import_roots[key] = root_path
        imported.append(layer)
    resolver = Resolver(scene, import_roots)
    row_ids = set()
    for layer in imported:
        for row in layer.rows:
            if row.kind == "mesh":
                row.pose = True
                row_ids.add(row.id)
    print("MESH rows selected", len(row_ids))
    options = {"journal_dir": os.path.join(folder, ".rig_layers", "journals"),
               "on_error": "skip", "create_boundary": True, "create_parents": True}
    report = apply_mod.apply_rows(scene, imported, resolver, row_ids, options)
    print("APPLY applied", len(report.applied), "skipped", len(report.skipped))
    for item in report.skipped[:20]:
        print("   SKIP", str(item.get("id", ""))[:150], "|", item["reason"][:140])
    for note in report.notes[:20]:
        print("   NOTE", note[:200])

    after = names()
    after_meshes = mesh_inventory(scene)
    added = sorted(set(after) - set(before))
    print("TARGET nodes before", len(before), "after", len(after), "added", len(added))
    kinds = {}
    for node in added:
        kinds[after[node]] = kinds.get(after[node], 0) + 1
    print("ADDED kinds", kinds)
    for node in added:
        if after[node] != "mesh":
            print("   ADDED NON MESH", after[node], node)
    result = compare(reference_meshes, after_meshes)
    print("MESH transforms after", len(after_meshes),
          "shapes", sum(len(v) for v in after_meshes.values()))
    print("MESH missing transforms", len(result["missing"]),
          "extra", len(result["extra"]), "problems", len(result["problems"]))
    print("MESH worst point diff", result["worst_point"],
          "worst normal diff", result["worst_normal"],
          "worst uv diff", result["worst_uv"])
    print("MESH shapes whose normal lock differs", len(result["lock_differences"]))
    for item in result["problems"][:20]:
        print("   PROBLEM", item)
    print("DONE")


if __name__ == "__main__":
    main()
