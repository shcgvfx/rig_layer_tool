"""Apply one layer file at a time, the way Apply next step does.

    mayapy.exe step_apply.py <source.ma> <work_dir>

The layers are applied in dependency order, each in its own run and journal, so
a break can be pinned to one step. The end state is compared with the source.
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

    ordered = apply_mod.order_layers(imported)
    print("STEP ORDER", [layer.id for layer in ordered])
    for index, layer in enumerate(ordered, 1):
        row_ids = [row.id for row in layer.rows]
        options = {"journal_dir": os.path.join(folder, ".rig_layers", "journals"),
                   "on_error": "skip", "create_boundary": True, "create_parents": True}
        report = apply_mod.apply_rows(scene, [layer], resolver, row_ids, options)
        print("STEP {}/{} {} rows {} applied {} skipped {}".format(
            index, len(ordered), layer.id, len(row_ids), len(report.applied),
            len(report.skipped)))
        reasons = collections.Counter(item["status"] + " | " + item["reason"][:140]
                                      for item in report.skipped)
        for reason, count in reasons.most_common(8):
            print("   STEP SKIP", count, reason)
        for note in report.notes[:8]:
            print("   STEP NOTE", note[:200])

    after = rt.snapshot()
    rt.report("stepped", before, after)
    print("DONE")


if __name__ == "__main__":
    main()
