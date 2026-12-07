"""Report which layers depend on which, by tab, for a layer folder.

Reads layer files only; no Maya needed.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from rig_layers.core import apply as apply_mod
from rig_layers.core import store
from rig_layers.core.schema import tab_for_kinds


def main(folder):
    layers = []
    for name in sorted(os.listdir(folder)):
        if not name.lower().endswith(".json") or name == store.MANIFEST_NAME:
            continue
        layer = store.read_layer(os.path.join(folder, name))
        layers.append(layer)
    print("folder:", folder)
    print("layers:", len(layers))
    for layer in layers:
        print("  {:18s} tab={} scope={:12s} rows={:4d} requires={} kinds={}".format(
            layer.id, layer.tab, layer.scope, len(layer.rows), layer.requires,
            ",".join(layer.kinds())))
    deps = apply_mod.layer_dependencies(layers)
    print()
    print("dependencies (layer -> layers it must come after):")
    for layer in layers:
        others = sorted(deps[layer.id])
        print("  {:18s} <- {}".format(layer.id, ", ".join(others) or "-"))
    print()
    print("order_layers:", [layer.id for layer in apply_mod.order_layers(layers)])
    by_tab = {}
    for layer in layers:
        by_tab.setdefault(layer.tab, []).append(layer)
    print()
    print("tabs present:", sorted(by_tab))
    for tab in sorted(by_tab):
        members = by_tab[tab]
        outside = []
        for layer in members:
            for other in sorted(deps[layer.id]):
                owner = next(item for item in layers if item.id == other)
                if owner.tab != tab:
                    outside.append("{}->{}(tab{})".format(layer.id, other, owner.tab))
        print("  tab {} exact subset: {} layer(s), cross-tab deps: {}".format(
            tab, len(members), ", ".join(outside) or "none"))
    print()
    for tab in sorted(by_tab):
        members = [layer for layer in layers if layer.tab <= tab]
        ids = {layer.id for layer in members}
        missing = []
        for layer in members:
            for other in sorted(deps[layer.id]):
                if other not in ids:
                    owner = next(item for item in layers if item.id == other)
                    missing.append("{}->{}(tab{})".format(layer.id, other, owner.tab))
        print("  cumulative tab<={}: {} layer(s), deps outside the set: {}".format(
            tab, len(members), ", ".join(missing) or "none"))


if __name__ == "__main__":
    main(sys.argv[1])
