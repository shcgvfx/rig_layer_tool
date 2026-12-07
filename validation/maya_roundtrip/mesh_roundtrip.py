"""Export, delete the three groups, apply once and compare the mesh shapes.

    mayapy.exe mesh_roundtrip.py <source.ma> <work_dir>

Runs on a copy of the source. The mesh kind now carries the shapes, so this
proves a mesh comes back with its vertices, connectivity, UVs, normals,
normal locks and shading group.
"""
import collections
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
from rig_layers.core import apply as apply_mod, capture as capture_mod, store
from rig_layers.core.identity import Resolver
from rig_layers.core.scene import MayaScene
from rig_layers.core.schema import Layer, referenced_root_keys, tab_for_kinds
from rig_layers.ui import registration
from rig_layers.ui.dialog import DEFAULT_KINDS

GROUPS = rt.GROUPS


def mesh_inventory(scene):
    inventory = {}
    for group in GROUPS:
        if not cmds.objExists(group):
            print('   INVENTORY missing group', group)
            continue
        listed = cmds.listRelatives(group, allDescendents=True, fullPath=True) or []
        print('   INVENTORY', group, 'descendants', len(listed))
        for node in cmds.listRelatives(group, allDescendents=True,
                                       fullPath=True) or []:
            if cmds.nodeType(node) != "transform":
                continue
            shapes = scene.mesh_shapes(node)
            if shapes:
                inventory[node] = shapes
    return inventory


def compare(before, after):
    missing = sorted(set(before) - set(after))
    extra = sorted(set(after) - set(before))
    worst_point = 0.0
    worst_normal = 0.0
    worst_normal_shape = ('', -1, [], [])
    normal_shapes = []
    lock_differences = []
    worst_uv = 0.0
    problems = []
    for path in sorted(set(before) & set(after)):
        old, new = before[path], after[path]
        if [shape["name"] for shape in old] != [shape["name"] for shape in new]:
            problems.append("shape names differ: " + path)
            continue
        for first, second in zip(old, new):
            if first["counts"] != second["counts"] or first["connects"] != second["connects"]:
                problems.append("connectivity differs: " + first["name"])
            for a, b in zip(first["points"], second["points"]):
                worst_point = max(worst_point, max(abs(x - y) for x, y in zip(a, b)))
            shape_worst = 0.0
            for index, (a, b) in enumerate(zip(first["normals"], second["normals"])):
                diff = max(abs(x - y) for x, y in zip(a, b))
                shape_worst = max(shape_worst, diff)
                if diff > worst_normal:
                    worst_normal = diff
                    worst_normal_shape = (first["name"], index, a, b)
            if shape_worst > 1e-6:
                normal_shapes.append((first["name"], round(shape_worst, 6)))
            if [uv["name"] for uv in first["uv_sets"]] != [uv["name"] for uv in second["uv_sets"]]:
                problems.append("uv set names differ: " + first["name"])
            else:
                for first_uv, second_uv in zip(first["uv_sets"], second["uv_sets"]):
                    if first_uv["counts"] != second_uv["counts"] or first_uv["ids"] != second_uv["ids"]:
                        problems.append("uv assignment differs: " + first["name"])
                    for a, b in zip(first_uv["u"], second_uv["u"]):
                        worst_uv = max(worst_uv, abs(a - b))
                    for a, b in zip(first_uv["v"], second_uv["v"]):
                        worst_uv = max(worst_uv, abs(a - b))
            if first["locked_vertices"] != second["locked_vertices"]:
                lock_differences.append(first["name"])
            if first["shading"] != second["shading"]:
                problems.append("shading differs: {} ({} -> {})".format(
                    first["name"], first["shading"], second["shading"]))
    return {"missing": missing, "extra": extra, "problems": problems,
            "worst_point": worst_point, "worst_normal": worst_normal,
            "worst_normal_shape": worst_normal_shape,
            "normal_shapes": normal_shapes,
            "lock_differences": lock_differences,
            "worst_uv": worst_uv}


def main():
    source, work = sys.argv[1], sys.argv[2]
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work)
    copy = os.path.join(work, "scene_copy.ma")
    shutil.copy2(source, copy)
    cmds.file(copy, open=True, force=True)
    folder = os.path.join(work, "roll_layers")
    scene = MayaScene()
    before = rt.snapshot()
    before_meshes = mesh_inventory(scene)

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

    cmds.delete(GROUPS)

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
    print("SINGLE applied", len(report.applied), "skipped", len(report.skipped))
    for item in report.skipped[:20]:
        print("   ROW", str(item.get("id", ""))[:170], "|", item["reason"][:140])
    for note in report.notes[:20]:
        print("   NOTE", note[:200])

    after = rt.snapshot()
    after_meshes = mesh_inventory(scene)
    result = compare(before_meshes, after_meshes)
    shapes_before = sum(len(v) for v in before_meshes.values())
    shapes_after = sum(len(v) for v in after_meshes.values())
    print("MESH transforms before", len(before_meshes), "after", len(after_meshes))
    print("MESH shapes before", shapes_before, "after", shapes_after)
    print("MESH missing transforms", len(result["missing"]),
          "extra", len(result["extra"]), "problems", len(result["problems"]))
    print("MESH worst point diff", result["worst_point"],
          "worst normal diff", result["worst_normal"],
          "worst uv diff", result["worst_uv"])
    print("MESH worst normal shape", result["worst_normal_shape"])
    print("MESH shapes with a normal difference", len(result["normal_shapes"]),
          result["normal_shapes"][:20])
    print("MESH shapes whose normal lock differs", len(result["lock_differences"]))
    for item in result["missing"][:10]:
        print("   MISSING", item)
    for item in result["extra"][:10]:
        print("   EXTRA", item)
    for item in result["problems"][:20]:
        print("   PROBLEM", item)
    rt.report("single", before, after)
    print("DONE")


if __name__ == "__main__":
    main()
