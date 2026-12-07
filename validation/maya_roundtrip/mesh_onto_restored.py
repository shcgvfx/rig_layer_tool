"""Apply a mesh-bearing export onto a scene whose groups are already restored.

    mayapy.exe mesh_onto_restored.py <backup_with_meshes.ma> <target_without_meshes.ma> <work_dir>

The target already holds the three groups with every transform but no mesh
shapes, which is what a scene saved after an Apply without geometry looks like.
This proves the mesh rows still create the shapes, and that nothing else in the
scene is duplicated or lost.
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
from mesh_roundtrip import compare, mesh_inventory
from rig_layers.core import apply as apply_mod, capture as capture_mod, store
from rig_layers.core.identity import Resolver
from rig_layers.core.scene import MayaScene
from rig_layers.core.schema import Layer, referenced_root_keys, tab_for_kinds
from rig_layers.ui import registration
from rig_layers.ui.dialog import DEFAULT_KINDS

GROUPS = rt.GROUPS


def group_nodes():
    counts = {}
    for group in GROUPS:
        if not cmds.objExists(group):
            counts[group] = -1
            continue
        listed = cmds.listRelatives(group, allDescendents=True, fullPath=True) or []
        counts[group] = len(listed)
    return counts


def export_layers(folder):
    scene = MayaScene()
    roots = {}
    for path in GROUPS:
        roots[registration.unique_root_key(path, roots)] = path
    resolver = Resolver(scene, roots)
    layers = []
    for key, path in roots.items():
        for tab, kinds in DEFAULT_KINDS.items():
            layer = capture_mod.capture_paths(
                scene, resolver, [path], kinds, registration.selection_layer_id(tab, key),
                tab, key, name_policy={"suffixes": {}}, profile={},
                include_descendants=True)
            if not layer.rows:
                continue
            layer.tab = tab_for_kinds(layer.kinds())
            layers.append(layer)
    for layer in layers:
        export = Layer(id=layer.id, tab=layer.tab, scope=layer.scope,
                       requires=layer.requires, name_policy=layer.name_policy,
                       rows=layer.rows, note=layer.note)
        export.roots = {k: roots[k] for k in referenced_root_keys(export) if roots.get(k)}
        store.write_layer(folder, export)
        store.update_manifest(folder, export, roots)
    return roots


def main():
    backup, target, work = sys.argv[1], sys.argv[2], sys.argv[3]
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work)

    cmds.file(backup, open=True, force=True)
    scene = MayaScene()
    reference = mesh_inventory(scene)
    print("REFERENCE transforms", len(reference),
          "shapes", sum(len(v) for v in reference.values()))
    print("REFERENCE group nodes", group_nodes())
    folder = os.path.join(work, "roll_layers")
    export_layers(folder)

    copy = os.path.join(work, "target_copy.ma")
    shutil.copy2(target, copy)
    cmds.file(copy, open=True, force=True)
    scene = MayaScene()
    before_nodes = group_nodes()
    before = mesh_inventory(scene)
    print("TARGET group nodes before", before_nodes)
    print("TARGET mesh transforms before", len(before),
          "shapes", sum(len(v) for v in before.values()))

    imported, import_roots = [], {}
    mesh_rows = 0
    for path in store.list_layer_files(folder):
        layer = store.read_layer(path)
        add, _conflicts, _unknown = registration.plan_import_roots(
            layer, dict(layer.roots) or store.roots_beside(path), import_roots)
        for key, root_path in add:
            import_roots[key] = root_path
        imported.append(layer)
        for row in layer.rows:
            if row.kind == "mesh":
                mesh_rows += 1
    print("EXPORT mesh rows", mesh_rows)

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
    reasons = {}
    for item in report.skipped:
        reasons[item["reason"][:80]] = reasons.get(item["reason"][:80], 0) + 1
    for reason, count in sorted(reasons.items(), key=lambda kv: -kv[1])[:15]:
        print("   SKIP", count, "|", reason)
    for note in report.notes[:20]:
        print("   NOTE", note[:200])

    after_nodes = group_nodes()
    after = mesh_inventory(scene)
    print("TARGET group nodes after", after_nodes)
    print("TARGET mesh transforms after", len(after),
          "shapes", sum(len(v) for v in after.values()))

    result = compare(reference, after)
    print("MESH missing transforms", len(result["missing"]),
          "extra", len(result["extra"]), "problems", len(result["problems"]))
    print("MESH worst point diff", result["worst_point"],
          "worst normal diff", result["worst_normal"],
          "worst uv diff", result["worst_uv"])
    print("MESH shapes with a normal difference", len(result["normal_shapes"]),
          result["normal_shapes"][:20])
    print("MESH shapes whose normal lock differs", len(result["lock_differences"]))
    for item in result["missing"][:10]:
        print("   MISSING", item)
    for item in result["extra"][:10]:
        print("   EXTRA", item)
    for item in result["problems"][:20]:
        print("   PROBLEM", item)
    for group in GROUPS:
        print("GROUP", group, "before", before_nodes.get(group),
              "after", after_nodes.get(group),
              "delta", (after_nodes.get(group, 0) - before_nodes.get(group, 0)))
    print("DONE")


if __name__ == "__main__":
    main()
