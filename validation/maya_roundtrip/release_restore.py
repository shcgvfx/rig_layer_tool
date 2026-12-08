"""Release and restore the constraints of a real rig, through the dialog code.

    mayapy.exe release_restore.py <source.ma> <layer_folder> <work_dir>

<layer_folder> is a folder a tab_apply or roundtrip run exported, so the rows
are the ones the tool really writes. The scene is opened from a copy, so the
source file is never touched.

The Dialog methods under test are bound to a stand-in that supplies the scene,
the resolver and the folder. Only the Qt parts are replaced: the row tables are
empty, and refresh() does nothing. Everything that decides which nodes are
released, writes nodeState and reverts the journal is the shipped code.
"""
import json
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

from rig_layers.core import journal, store
from rig_layers.core.identity import Resolver
from rig_layers.core.scene import MayaScene
from rig_layers.ui import registration
from rig_layers.ui.dialog import Dialog, RELEASED_STATE, TABS


class _EmptyTable:
    """A row table with no rows, so sync_table_state has nothing to read."""

    def rowCount(self):
        return 0


class _StandIn:
    """What the Dialog methods under test read, without a Qt widget."""

    def __init__(self, scene, resolver, folder, layers):
        self._scene = scene
        self._resolver = resolver
        self._folder = folder
        self._layers = layers
        self.tables = {tab: _EmptyTable() for tab, _title in TABS}
        self.lines = []

    def scene(self):
        return self._scene

    def resolver(self):
        return self._resolver

    def folder(self):
        return self._folder

    def say(self, message):
        self.lines.append(message)

    def refresh(self):
        pass

    def sync_table_state(self, table):
        pass

    def checked_rows(self):
        return list(self._layers), [row.id for layer in self._layers
                                    for row in layer.rows if row.use]


def bind(stand):
    for name in ("constraint_targets", "release_constraints",
                 "restore_constraints", "_journal_folder"):
        setattr(stand, name, getattr(Dialog, name).__get__(stand))
    stand._release_journals = Dialog._release_journals


def states(paths):
    return {path: cmds.getAttr(path + ".nodeState") for path in paths}


def matrices(nodes):
    result = {}
    for node in nodes:
        try:
            result[node] = cmds.xform(node, query=True, worldSpace=True, matrix=True)
        except Exception:
            continue
    return result


def main():
    source, layer_folder, work = sys.argv[1], sys.argv[2], sys.argv[3]
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work)
    copy = os.path.join(work, "scene_copy.ma")
    shutil.copy2(source, copy)
    cmds.file(copy, open=True, force=True)

    scene = MayaScene()
    layers, roots = [], {}
    for path in store.list_layer_files(layer_folder):
        layer = store.read_layer(path)
        if "constraint" not in layer.kinds():
            continue
        add, _conflicts, _unknown = registration.plan_import_roots(
            layer, dict(layer.roots) or store.roots_beside(path), roots)
        for key, root_path in add:
            roots[key] = root_path
        layers.append(layer)
    if not layers:
        raise SystemExit("no constraint layer in " + layer_folder)
    resolver = Resolver(scene, roots)

    stand = _StandIn(scene, resolver, os.path.join(work, "workspace"), layers)
    bind(stand)

    paths, notes = stand.constraint_targets()
    result = {"layers": [layer.id for layer in layers],
              "targets": len(paths), "notes": notes}
    if not paths:
        print("PROBE_JSON " + json.dumps(result, ensure_ascii=False))
        raise SystemExit("no constraint row resolved to a constraint node")

    before_states = states(paths)
    tracked = sorted({node for node in cmds.ls(long=True) or []})
    before_matrices = matrices(tracked)

    # A constraint that really drives: its destination has to stop following
    # its target while the node is released.
    probe = paths[0]
    kind = cmds.nodeType(probe)
    targets = cmds.listConnections(probe + ".target", source=True,
                                   destination=False) or []
    destination = ""
    for channel in ("constraintTranslate", "constraintRotate", "constraintScale"):
        for axis in "XYZ":
            plug = probe + "." + channel + axis
            if not cmds.objExists(plug):
                continue
            found = cmds.listConnections(plug, source=False, destination=True) or []
            if found:
                destination = found[0]
                break
        if destination:
            break
    result["probe"] = {"node": probe, "type": kind, "target": targets[0] if targets else "",
                       "destination": destination}

    stand.release_constraints()
    released = states(paths)
    result["released_all_blocking"] = all(value != 0 for value in released.values())
    result["released_written_value"] = RELEASED_STATE
    result["nodes_still_there"] = all(cmds.objExists(path) for path in paths)

    # The target is moved out and back again, so the scene is the same one the
    # release started from. A destination that is driven has to follow while
    # the constraint is live and has to stay put while it is released.
    def follows(target):
        rest = cmds.xform(destination, query=True, worldSpace=True, matrix=True)
        cmds.move(1.0, 0.0, 0.0, target, relative=True, worldSpace=True)
        moved = cmds.xform(destination, query=True, worldSpace=True, matrix=True)
        cmds.move(-1.0, 0.0, 0.0, target, relative=True, worldSpace=True)
        return max(abs(a - b) for a, b in zip(rest, moved)) > 1e-6

    target = cmds.ls(targets[0], long=True)[0] if targets else ""
    if destination and target:
        result["released_destination_follows_target"] = follows(target)

    stand.restore_constraints()
    restored = states(paths)
    result["restored_to_before"] = restored == before_states
    if destination and target:
        result["restored_destination_follows_target"] = follows(target)
    after_matrices = matrices(tracked)
    worst = 0.0
    for node, value in before_matrices.items():
        other = after_matrices.get(node)
        if not other:
            continue
        worst = max(worst, max(abs(a - b) for a, b in zip(value, other)))
    result["worst_matrix_diff_after_restore"] = worst

    # The journal is marked reverted, so a second restore has nothing to do.
    folder = stand._journal_folder()
    result["open_release_journals"] = len(Dialog._release_journals(folder))
    result["log"] = stand.lines[-6:]
    print("PROBE_JSON " + json.dumps(result, ensure_ascii=False))
    print("DONE")


if __name__ == "__main__":
    main()
