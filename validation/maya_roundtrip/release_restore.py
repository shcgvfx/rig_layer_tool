"""Release and restore the constraints of a real rig, through the dialog code.

    mayapy.exe release_restore.py <source.ma> <layer_folder> <work_dir>

<layer_folder> is a folder a tab_apply or roundtrip run exported, so the rows
are the ones the tool really writes. The scene is opened from a copy, so the
source file is never touched.

Both release modes are run one after the other on the same copy: zero writes
every target weight to 0, disconnect takes the constraint outputs off. The
Dialog methods under test are bound to a stand-in that supplies the scene, the
resolver and the folder. Only the Qt parts are replaced: the row tables are
empty, and refresh() does nothing. Everything that decides which nodes are
released, writes the scene and reverts the journal is the shipped code.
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

from rig_layers.core import store
from rig_layers.core.identity import Resolver
from rig_layers.core.scene import MayaScene
from rig_layers.ui import registration
from rig_layers.ui.dialog import (RELEASE_DISCONNECT, RELEASE_ZERO, Dialog, TABS)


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
    for name in ("constraint_targets", "_release_ops", "release_constraints",
                 "restore_constraints", "_journal_folder"):
        setattr(stand, name, getattr(Dialog, name).__get__(stand))
    stand._release_journals = Dialog._release_journals
    stand._release_mode = Dialog._release_mode


def weight_state(paths):
    """weight plug -> (value, driving plug or '')."""
    result = {}
    for path in paths:
        kind = cmds.nodeType(path)
        for alias in (getattr(cmds, kind)(path, query=True, weightAliasList=True) or []):
            plug = path + '.' + alias
            result[plug] = (cmds.getAttr(plug),
                            cmds.connectionInfo(plug, sourceFromDestination=True) or '')
    return result


def output_state(paths):
    """Every constraint output that drives something, as source -> destination."""
    result = {}
    for path in paths:
        for attr in (cmds.listAttr(path) or []):
            if not attr.startswith('constraint'):
                continue
            plug = path + '.' + attr
            for dst in (cmds.listConnections(plug, source=False, destination=True,
                                             plugs=True) or []):
                result[plug] = dst
    return result


def matrices(nodes):
    result = {}
    for node in nodes:
        try:
            result[node] = cmds.xform(node, query=True, worldSpace=True, matrix=True)
        except Exception:
            continue
    return result


def find_probe(paths):
    """A constraint whose destination really follows its target while it is live."""
    for path in paths:
        kind = cmds.nodeType(path)
        targets = cmds.listConnections(path + '.target', source=True,
                                       destination=False) or []
        destination = ''
        for attr in (cmds.listAttr(path) or []):
            if not attr.startswith('constraint'):
                continue
            found = cmds.listConnections(path + '.' + attr, source=False,
                                         destination=True) or []
            if found:
                destination = found[0]
                break
        if not targets or not destination:
            continue
        target = cmds.ls(targets[0], long=True)[0]
        rest = cmds.xform(destination, query=True, worldSpace=True, matrix=True)
        cmds.move(1.0, 0.0, 0.0, target, relative=True, worldSpace=True)
        moved = cmds.xform(destination, query=True, worldSpace=True, matrix=True)
        cmds.move(-1.0, 0.0, 0.0, target, relative=True, worldSpace=True)
        if max(abs(a - b) for a, b in zip(rest, moved)) > 1e-6:
            return {'node': path, 'type': kind, 'target': target,
                    'destination': destination}
    return {}


def follows(probe):
    """True when the destination still follows the target."""
    target, destination = probe['target'], probe['destination']
    rest = cmds.xform(destination, query=True, worldSpace=True, matrix=True)
    cmds.move(1.0, 0.0, 0.0, target, relative=True, worldSpace=True)
    moved = cmds.xform(destination, query=True, worldSpace=True, matrix=True)
    cmds.move(-1.0, 0.0, 0.0, target, relative=True, worldSpace=True)
    return max(abs(a - b) for a, b in zip(rest, moved)) > 1e-6


def worst_diff(before, after):
    worst = 0.0
    for node, value in before.items():
        other = after.get(node)
        if not other:
            continue
        worst = max(worst, max(abs(a - b) for a, b in zip(value, other)))
    return worst


def run_mode(stand, mode, paths, probe, tracked, before_matrices):
    before_weights = weight_state(paths)
    before_outputs = output_state(paths)
    result = {'mode': mode}

    stand.release_constraints(mode)
    released_weights = weight_state(paths)
    released_outputs = output_state(paths)

    if mode == RELEASE_ZERO:
        result['weights_all_zero'] = all(value == 0.0
                                         for value, _ in released_weights.values())
        result['driven_weights_cut'] = sum(
            1 for plug, (_, source) in before_weights.items()
            if source and released_weights[plug][1] == '')
        result['driven_weights_before'] = sum(
            1 for _value, source in before_weights.values() if source)
        result['outputs_untouched'] = released_outputs == before_outputs
    else:
        result['outputs_all_off'] = not released_outputs
        result['weights_untouched'] = released_weights == before_weights

    if probe:
        result['released_destination_follows_target'] = follows(probe)

    stand.restore_constraints()
    result['weights_restored'] = weight_state(paths) == before_weights
    result['outputs_restored'] = output_state(paths) == before_outputs
    if probe:
        result['restored_destination_follows_target'] = follows(probe)
    result['worst_matrix_diff_after_restore'] = worst_diff(before_matrices,
                                                            matrices(tracked))
    result['nodes_still_there'] = all(cmds.objExists(path) for path in paths)
    return result


def main():
    source, layer_folder, work = sys.argv[1], sys.argv[2], sys.argv[3]
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work)
    copy = os.path.join(work, 'scene_copy.ma')
    shutil.copy2(source, copy)
    cmds.file(copy, open=True, force=True)

    scene = MayaScene()
    layers, roots = [], {}
    for path in store.list_layer_files(layer_folder):
        layer = store.read_layer(path)
        if 'constraint' not in layer.kinds():
            continue
        add, _conflicts, _unknown = registration.plan_import_roots(
            layer, dict(layer.roots) or store.roots_beside(path), roots)
        for key, root_path in add:
            roots[key] = root_path
        layers.append(layer)
    if not layers:
        raise SystemExit('no constraint layer in ' + layer_folder)
    resolver = Resolver(scene, roots)

    stand = _StandIn(scene, resolver, os.path.join(work, 'workspace'), layers)
    bind(stand)

    paths, notes = stand.constraint_targets()
    result = {'layers': [layer.id for layer in layers], 'targets': len(paths),
              'notes': notes}
    if not paths:
        print('PROBE_JSON ' + json.dumps(result, ensure_ascii=False))
        raise SystemExit('no constraint row resolved to a constraint node')

    tracked = sorted(set(cmds.ls(long=True) or []))
    before_matrices = matrices(tracked)
    probe = find_probe(paths)
    result['probe'] = probe
    result['scene_constraints'] = len(cmds.ls(type='constraint') or [])

    for mode in (RELEASE_ZERO, RELEASE_DISCONNECT):
        result[mode] = run_mode(stand, mode, paths, probe, tracked, before_matrices)

    folder = stand._journal_folder()
    result['open_release_journals'] = len(Dialog._release_journals(folder))
    result['log'] = stand.lines[-12:]
    print('PROBE_JSON ' + json.dumps(result, ensure_ascii=False))
    print('DONE')


if __name__ == '__main__':
    main()
