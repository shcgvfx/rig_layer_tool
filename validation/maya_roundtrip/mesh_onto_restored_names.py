"""Name the nodes an apply adds to a scene that already holds the groups.

    mayapy.exe mesh_onto_restored_names.py <backup_with_meshes.ma> <target_without_meshes.ma> <work_dir>

mesh_onto_restored.py counts nodes; this one lists the names that exist after
the apply but not in the backup, so an unexpected extra node can be identified.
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
            row.pose = True
            row_ids.add(row.id)
    options = {"journal_dir": os.path.join(folder, ".rig_layers", "journals"),
               "on_error": "skip", "create_boundary": True, "create_parents": True}
    report = apply_mod.apply_rows(scene, imported, resolver, row_ids, options)
    print("APPLY applied", len(report.applied), "skipped", len(report.skipped))

    after = names()
    added = sorted(set(after) - set(reference))
    removed = sorted(set(reference) - set(after))
    print("REFERENCE nodes", len(reference), "TARGET before", len(before),
          "TARGET after", len(after))
    print("ADDED beyond the backup", len(added))
    for node in added:
        short = node.rsplit("|", 1)[-1]
        twin = [n for n in reference if n.rsplit("|", 1)[-1] == short]
        print("   ADDED", after[node], node, "| same short name in backup:", len(twin))
    print("REMOVED compared with the backup", len(removed))
    for node in removed[:40]:
        print("   REMOVED", reference[node], node)
    print("DONE")


if __name__ == "__main__":
    main()
