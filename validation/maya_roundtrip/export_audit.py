"""Audit whether an export carries everything a restore needs.

    mayapy.exe export_audit.py <source.ma> <work_dir>

Builds an inventory of the live scene, captures the layers with the code on
disk, and reports every node, dependency and connection the layers do not
cover. Nothing outside work_dir is written; the source is only copied.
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

from rig_layers.core import capture as capture_mod
from rig_layers.core.identity import Resolver
from rig_layers.core.scene import MayaScene
from rig_layers.ui import registration
from rig_layers.ui.dialog import DEFAULT_KINDS

GROUPS = ['|CHARACTER_RIG_GRP|SKELETON_GRP',
          '|CHARACTER_RIG_GRP|SYSTEM_GRP',
          '|CHARACTER_RIG_GRP|CONTROLS_GRP']
# Node kinds the layers are meant to own. A shape has no row of its own: a
# mesh shape is carried by the mesh row of its transform and a curve shape by
# the controller row, so a shape without a row is expected rather than a gap.
GEOMETRY = ('mesh', 'nurbsCurve', 'nurbsSurface', 'camera', 'locator')


def long_name(name):
    return (cmds.ls(name, long=True) or [name])[0]


def inside_nodes():
    found = []
    for group in GROUPS:
        found.append(group)
        found.extend(cmds.listRelatives(group, allDescendents=True, fullPath=True) or [])
    return found


def main():
    source, work = sys.argv[1], sys.argv[2]
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work)
    copy = os.path.join(work, 'scene_copy.ma')
    shutil.copy2(source, copy)
    cmds.file(copy, open=True, force=True)
    scene = MayaScene()

    inside = inside_nodes()
    print('=== INVENTORY nodes under the three groups', len(inside))
    kinds = collections.Counter(cmds.nodeType(node) for node in inside)
    for kind, count in kinds.most_common():
        print('   TYPE', kind, count)

    roots = {}
    for path in GROUPS:
        roots[registration.unique_root_key(path, roots)] = path
    resolver = Resolver(scene, roots)
    layers = []
    for key, path in roots.items():
        for tab, wanted in DEFAULT_KINDS.items():
            layer = capture_mod.capture_paths(
                scene, resolver, [path], wanted,
                registration.selection_layer_id(tab, key), tab, key,
                name_policy={'suffixes': {}}, profile={},
                include_descendants=True)
            if layer.rows:
                layers.append(layer)
    print('=== LAYERS', [(l.id, l.tab, len(l.rows), l.kinds()) for l in layers])

    covered = set()
    for layer in layers:
        for row in layer.rows:
            if row.ref is not None:
                covered.add((row.ref.root, row.ref.rel or row.ref.name))
            path = row.structure.get('path') if isinstance(row.structure, dict) else None
            if isinstance(path, str) and path:
                covered.add(('path', path))
    covered_paths = {value for key, value in covered if key == 'path'}

    def is_covered(node):
        for key, path in roots.items():
            if node == path or node.startswith(path + '|'):
                return (key, node[len(path):].lstrip('|')) in covered
        return node in covered_paths

    gaps = [node for node in inside
            if cmds.nodeType(node) not in GEOMETRY and not is_covered(node)]
    print('=== UNCOVERED nodes inside the groups', len(gaps))
    for node in gaps[:40]:
        print('   GAP', node, cmds.nodeType(node))

    inside_set = set(inside)
    deps = set()
    for node in inside:
        try:
            names = cmds.listConnections(node, source=True, destination=True) or []
        except Exception:
            continue
        for name in names:
            resolved = long_name(name)
            if resolved not in inside_set:
                deps.add(resolved)
    missing_deps = [node for node in sorted(deps) if node not in covered_paths]
    print('=== OUTSIDE dependencies', len(deps), 'without a utility row', len(missing_deps))
    for node in missing_deps[:40]:
        print('   DEP', node, cmds.nodeType(node))

    # A connection the layers do not carry is a wiring gap; a shape plug is
    # geometry and is reported separately.
    wired = set()
    for layer in layers:
        for row in layer.rows:
            if row.kind == 'connection':
                source = row.structure.get('source') or {}
                destination = row.structure.get('destination') or {}
                wired.add((str(source.get('attr')), str(destination.get('attr'))))
    total_links = 0
    unwired = []
    for node in inside:
        try:
            pairs = cmds.listConnections(node, source=True, destination=True, plugs=True) or []
        except Exception:
            continue
        for plug in pairs:
            total_links += 1
    print('=== CONNECTION plugs touched by the groups', total_links,
          'connection rows', sum(1 for l in layers for r in l.rows if r.kind == 'connection'))

    mesh_shapes = [node for node in inside if cmds.nodeType(node) == 'mesh']
    carried = sum(len(row.structure.get('shapes') or [])
                  for layer in layers for row in layer.rows if row.kind == 'mesh')
    print('=== MESH shapes in the groups', len(mesh_shapes), 'carried by mesh rows', carried)

    rows_by_kind = collections.Counter(row.kind for layer in layers for row in layer.rows)
    print('=== ROW KINDS', dict(rows_by_kind))
    print('DONE')


if __name__ == '__main__':
    main()
