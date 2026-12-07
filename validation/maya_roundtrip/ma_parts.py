"""Split the three rig groups into .ma parts and restore them by import.

    mayapy.exe ma_parts.py <source.ma> <work_dir>

Measures what a part based .ma export keeps or loses, next to the JSON layers.
Nothing outside work_dir is written; the source scene is only copied.
"""
import os
import shutil
import sys

import maya.standalone
maya.standalone.initialize(name='python')
import maya.cmds as cmds

GROUPS = ['|CHARACTER_RIG_GRP|SKELETON_GRP',
          '|CHARACTER_RIG_GRP|SYSTEM_GRP',
          '|CHARACTER_RIG_GRP|CONTROLS_GRP']
DG_TYPES = ('reverse', 'unitConversion', 'skinCluster', 'dagPose', 'ikHandle',
            'ikEffector', 'parentConstraint', 'pointConstraint', 'orientConstraint',
            'scaleConstraint', 'aimConstraint', 'poleVectorConstraint', 'animCurveUA',
            'multiplyDivide', 'plusMinusAverage', 'mesh', 'nurbsCurve')


def inside_nodes():
    found = []
    for group in GROUPS:
        if not cmds.objExists(group):
            continue
        found.append(group)
        found.extend(cmds.listRelatives(group, allDescendents=True, fullPath=True) or [])
    return found


def dg_counts():
    return {t: len(cmds.ls(type=t) or []) for t in DG_TYPES}


def outside_deps(inside):
    """Nodes outside the three groups that the groups are wired to."""
    inside_set = set(inside)
    deps = set()
    for node in inside:
        try:
            names = cmds.listConnections(node, source=True, destination=True) or []
        except Exception:
            continue
        for name in names:
            try:
                long_name = (cmds.ls(name, long=True) or [name])[0]
            except Exception:
                long_name = name
            if long_name not in inside_set:
                deps.add(long_name)
    return deps


def main():
    source, work = sys.argv[1], sys.argv[2]
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work)
    copy = os.path.join(work, 'scene_copy.ma')
    shutil.copy2(source, copy)
    cmds.file(copy, open=True, force=True)

    inside = inside_nodes()
    before_dg = dg_counts()
    before_types = {node: cmds.nodeType(node) for node in inside}
    print('BEFORE nodes', len(inside), 'dg', before_dg)

    deps = outside_deps(inside)
    print('OUTSIDE deps', len(deps), sorted(deps)[:40])

    parts = []
    exported = set()
    for group in GROUPS:
        nodes = [group] + (cmds.listRelatives(group, allDescendents=True, fullPath=True) or [])
        own = sorted(node for node in deps if node not in exported)
        exported.update(own)
        # Selecting a descendant next to its ancestor makes exportSelected write
        # that descendant twice, once inside the hierarchy and once as a root,
        # so only the roots are selected and the descendants come along.
        selection = [group] + own
        selected = set(selection)
        reparent = []
        for node in selection:
            parents = cmds.listRelatives(node, parent=True, fullPath=True) or []
            if parents and parents[0] not in selected:
                reparent.append((node.rsplit('|', 1)[-1], parents[0]))
        path = os.path.join(work, group.rsplit('|', 1)[-1] + '.ma')
        cmds.select(clear=True)
        cmds.select(selection, replace=True, noExpand=True)
        cmds.file(path, exportSelected=True, type='mayaAscii', force=True)
        parts.append((group, path, reparent))
        print('PART', group.rsplit('|', 1)[-1], 'nodes', len(nodes), 'own deps', len(own),
              'roots to reparent', len(reparent), 'bytes', os.path.getsize(path))

    cmds.delete(GROUPS)
    print('AFTER DELETE dg', dg_counts())

    for group, path, reparent in parts:
        cmds.file(path, type='mayaAscii', force=True, ignoreVersion=True,
                  **{'import': True})
        moved = 0
        for leaf, parent_path in reparent:
            node = '|' + leaf
            if cmds.objExists(node) and cmds.objExists(parent_path):
                cmds.parent(node, parent_path)
                moved += 1
        print('IMPORTED', os.path.basename(path), 'reparented', moved)

    print('DIAG assemblies', cmds.ls(assemblies=True, long=True))
    print('DIAG CHARACTER_RIG_GRP*', cmds.ls('CHARACTER_RIG_GRP*', long=True))
    print('DIAG SKELETON_GRP*', cmds.ls('SKELETON_GRP*', long=True))
    print('DIAG CONTROLS_GRP*', cmds.ls('CONTROLS_GRP*', long=True))

    after = inside_nodes()
    after_types = {node: cmds.nodeType(node) for node in after}
    after_dg = dg_counts()
    missing = sorted(set(before_types) - set(after_types))
    extra = sorted(set(after_types) - set(before_types))
    typed = [n for n in set(before_types) & set(after_types)
             if before_types[n] != after_types[n]]
    print('RESULT nodes before', len(before_types), 'after', len(after_types))
    print('RESULT missing', len(missing), 'extra', len(extra), 'type mismatch', len(typed))
    for node in missing[:30]:
        print('   MISSING', node, before_types[node])
    for node in extra[:30]:
        print('   EXTRA', node, after_types[node])
    print('RESULT dg before', before_dg)
    print('RESULT dg after ', after_dg)
    diff = {t: (before_dg[t], after_dg[t]) for t in DG_TYPES
            if before_dg[t] != after_dg[t]}
    print('RESULT dg differences', diff)
    print('DONE')


if __name__ == '__main__':
    main()
