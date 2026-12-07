"""Read only check of exported layer files.

Answers three questions without Maya:
  1. which root rows an import has to restore, and from where;
  2. whether every row of a run is ordered after the rows it points at;
  3. which other layers a layer depends on.

Usage: python analyze_layer_order.py <layer folder> [layer id ...]
"""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from rig_layers.core import store
from rig_layers.core.apply import order_run
from rig_layers.core.schema import referenced_root_keys
from rig_layers.ui import registration


def ref_key(ref):
    return (str(ref.get('root') or ''), str(ref.get('rel') or ref.get('name') or ''))


def collect_refs(data, found):
    if isinstance(data, dict):
        if isinstance(data.get('root'), str) and data.get('root'):
            found.append(ref_key(data))
        for value in data.values():
            collect_refs(value, found)
    elif isinstance(data, (list, tuple)):
        for value in data:
            collect_refs(value, found)
    return found


def own_key(row):
    if row.ref is None:
        return None
    return (row.ref.root, row.ref.rel or row.ref.name)


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    folder = argv[1]
    wanted = set(argv[2:])
    paths = [path for path in store.list_layer_files(folder)
             if not wanted or os.path.splitext(os.path.basename(path))[0] in wanted]
    manifest_roots = store.roots_beside(os.path.join(folder, 'x.json'))
    layers = []
    for path in paths:
        try:
            layers.append(store.read_layer(path))
        except Exception as error:
            print('skip {}: {}'.format(os.path.basename(path), error))
    index = {}
    for layer in layers:
        for row in layer.rows:
            key = own_key(row)
            if key is not None:
                index.setdefault(key, []).append((layer.id, row.id))
    print('layers: {}   manifest roots: {}'.format(len(layers), sorted(manifest_roots)))
    problems = 0
    for layer in layers:
        available = dict(layer.roots) or manifest_roots
        add, conflicts, unknown = registration.plan_import_roots(layer, available, {})
        print('\n{}  rows={} tab={} scope={}'.format(layer.id, len(layer.rows), layer.tab,
                                                     layer.scope))
        print('  roots in file: {}'.format(sorted(layer.roots) or 'none (needs manifest)'))
        print('  roots to add: {}'.format([key for key, _path in add] or 'none'))
        if conflicts:
            problems += 1
            print('  root conflicts: {}'.format(conflicts))
        if unknown:
            problems += 1
            print('  roots with no known path: {}'.format(unknown))
        deps = {}
        for row in layer.rows:
            for key in collect_refs(row.structure, []):
                for other_id, _other_row in index.get(key, []):
                    if other_id != layer.id:
                        deps[other_id] = deps.get(other_id, 0) + 1
        print('  depends on layers: {}'.format(
            ', '.join('{} ({})'.format(name, count) for name, count in sorted(deps.items()))
            or 'none'))
    by_tab = sorted(layers, key=lambda item: (item.tab, layers.index(item)))
    plan = order_run(by_tab)
    position = {row.id: index for index, (_layer, row) in enumerate(plan)}
    print('\nrun order: {} row(s)'.format(len(plan)))
    blocks = []
    for layer, _row in plan:
        if not blocks or blocks[-1] != layer.id:
            blocks.append(layer.id)
    print('  layer blocks: {}'.format(' -> '.join(blocks)))
    late = []
    for layer, row in plan:
        for key in collect_refs(row.structure, []):
            for other_layer, other_row in index.get(key, []):
                if other_row != row.id and position[other_row] > position[row.id]:
                    late.append((layer.id, row.id, other_layer, other_row))
    if late:
        problems += 1
        print('  rows applied before a node they point at: {}'.format(len(late)))
        for item in late[:10]:
            print('    {}:{} needs {}:{}'.format(*item))
    else:
        print('  every row comes after the nodes it points at')
    print('\nproblems: {}'.format(problems))
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))
