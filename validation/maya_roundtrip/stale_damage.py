"""How much of the rig an old layer folder leaves in the wrong place.

    mayapy.exe stale_damage.py <source.ma> <work_dir> <layers_dir>

Applies the folder the way the dialog does, in one run, and counts every node
whose world matrix came back somewhere else. Nothing outside work_dir is
written; the source is only copied.
"""
import collections
import os
import shutil
import sys

import maya.standalone
maya.standalone.initialize(name='python')
import maya.cmds as cmds

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.dirname(os.path.dirname(HERE))
for _p in (TOOL, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import roundtrip as rt
from rig_layers.core import apply as apply_mod, store
from rig_layers.core.identity import Resolver
from rig_layers.core.scene import MayaScene
from rig_layers.ui import registration

GROUPS = rt.GROUPS
TOLERANCE = 1e-4


def misplaced(before, after):
    """Nodes whose world matrix moved by more than the tolerance."""
    rows = []
    for node, matrix in before["matrix"].items():
        restored = after["matrix"].get(node)
        if not restored:
            continue
        diff = max(abs(a - b) for a, b in zip(matrix, restored))
        if diff > TOLERANCE:
            rows.append((diff, node))
    rows.sort(reverse=True)
    return rows


def main():
    source, work, layers_dir = sys.argv[1], sys.argv[2], sys.argv[3]
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work)
    copy = os.path.join(work, 'scene_copy.ma')
    shutil.copy2(source, copy)
    cmds.file(copy, open=True, force=True)
    scene = MayaScene()
    before = rt.snapshot()

    cmds.delete(GROUPS)

    imported, import_roots = [], {}
    for path in store.list_layer_files(layers_dir):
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
    options = {"journal_dir": os.path.join(work, "journals"),
               "on_error": "skip", "create_boundary": True, "create_parents": True}
    report_ = apply_mod.apply_rows(scene, imported, resolver, row_ids, options)
    print('APPLIED', len(report_.applied), 'skipped', len(report_.skipped))
    for reason, count in collections.Counter(
            item["status"] + " | " + item["reason"][:150]
            for item in report_.skipped).most_common(20):
        print('   SKIP', count, reason)

    after = rt.snapshot()
    rows = misplaced(before, after)
    total = len([n for n in before["matrix"] if n in after["matrix"]])
    print('MISPLACED', len(rows), 'of', total, 'compared nodes')
    for diff, node in rows[:25]:
        print('   MOVED', round(diff, 4), node)
    print('DONE')


if __name__ == '__main__':
    main()
