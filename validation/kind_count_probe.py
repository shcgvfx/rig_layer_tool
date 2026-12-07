"""Count rows per kind across a layer folder. No Maya needed."""
import collections
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from rig_layers.core import store


def main(folder):
    kinds = collections.Counter()
    per_layer = {}
    for path in store.list_layer_files(folder):
        layer = store.read_layer(path)
        counts = collections.Counter(row.kind for row in layer.rows)
        per_layer[layer.id] = counts
        kinds.update(counts)
    print("KINDS", dict(kinds))
    for layer_id, counts in sorted(per_layer.items()):
        print("  ", layer_id, dict(counts))


if __name__ == "__main__":
    main(sys.argv[1])
