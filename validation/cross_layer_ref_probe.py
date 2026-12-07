"""Show which rows make one layer depend on another, and why."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from rig_layers.core import apply as apply_mod
from rig_layers.core import store


def main(folder, want_from, want_to):
    layers = []
    for name in sorted(os.listdir(folder)):
        if not name.lower().endswith(".json") or name == store.MANIFEST_NAME:
            continue
        layers.append(store.read_layer(os.path.join(folder, name)))
    index = {}
    for layer in layers:
        for row in layer.rows:
            if row.ref is not None:
                index.setdefault((row.ref.root, row.ref.rel or row.ref.name), []).append(
                    (layer.id, row.id, row.kind))
            path = row.structure.get("path") if isinstance(row.structure, dict) else None
            if isinstance(path, str) and path:
                index.setdefault(("path", path), []).append((layer.id, row.id, row.kind))
    hits = []
    for layer in layers:
        if layer.id != want_from:
            continue
        for row in layer.rows:
            for key in apply_mod._collect_ref_keys(row.structure, []):
                for owner, row_id, kind in index.get(key, ()):
                    if owner == want_to:
                        hits.append((row.id, row.kind, key, row_id, kind))
    print("{} rows referencing nodes created by {}: {}".format(want_from, want_to, len(hits)))
    for row_id, kind, key, other_id, other_kind in hits[:20]:
        print("  {} [{}] -> key {} created by {} [{}]".format(
            row_id, kind, key, other_id, other_kind))
    if hits:
        row_id = hits[0][0]
        layer = next(item for item in layers if item.id == want_from)
        row = layer.row_by_id(row_id)
        print()
        print("structure of {}:".format(row_id))
        print("  " + repr(row.structure)[:1500])
        print("parent:", row.parent)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])
