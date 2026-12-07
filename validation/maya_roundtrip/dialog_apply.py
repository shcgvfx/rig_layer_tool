"""Apply every layer in one run, exactly the way the dialog does.

    mayapy.exe dialog_apply.py <source.ma> <work_dir>

The dialog hands every checked layer to a single apply_rows call. The staged
round trip applies tab by tab instead, so this covers the path a user takes.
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
from rig_layers.core.schema import Layer, referenced_root_keys, tab_for_kinds
from rig_layers.ui import registration
from rig_layers.ui.dialog import DEFAULT_KINDS

GROUPS = rt.GROUPS


def main():
    source, work = sys.argv[1], sys.argv[2]
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work)
    copy = os.path.join(work, 'scene_copy.ma')
    shutil.copy2(source, copy)
    cmds.file(copy, open=True, force=True)
    folder = os.path.join(work, 'roll_layers')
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
                tab, key, name_policy={'suffixes': {}}, profile={},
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
    started = time.time()
    report_ = apply_mod.apply_rows(scene, imported, resolver, row_ids, options)
    print('SINGLE applied', len(report_.applied), 'skipped', len(report_.skipped),
          'seconds', round(time.time() - started, 1))
    reasons = collections.Counter(item["status"] + " | " + item["reason"][:160]
                                  for item in report_.skipped)
    for reason, count in reasons.most_common(25):
        print('   SKIP', count, reason)
    for item in report_.skipped[:30]:
        print('   ROW', str(item.get('id', ''))[:170], '|', item['reason'][:120])
    for note in report_.notes[:25]:
        print('   NOTE', note[:220])

    after = rt.snapshot()
    rt.report('single', before, after)
    rt.report_details(before, after)
    print('DONE')


if __name__ == '__main__':
    main()
