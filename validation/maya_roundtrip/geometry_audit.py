"""Report what the geometry under the three rig groups is made of.

Read-only: opens a copy of the scene and writes the inventory to a file.
"""
import json
import os
import sys

import maya.standalone
maya.standalone.initialize(name='python')
import maya.cmds as cmds

SCENE = sys.argv[1]
OUT = sys.argv[2]
GROUPS = ['|CHARACTER_RIG_GRP|SKELETON_GRP',
          '|CHARACTER_RIG_GRP|SYSTEM_GRP',
          '|CHARACTER_RIG_GRP|CONTROLS_GRP']


def main():
    cmds.file(SCENE, open=True, force=True, prompt=False)
    rows = []
    for group in GROUPS:
        if not cmds.objExists(group):
            continue
        for node in cmds.listRelatives(group, allDescendents=True, fullPath=True) or []:
            kind = cmds.nodeType(node)
            if kind not in ('mesh', 'nurbsCurve', 'nurbsSurface', 'subdiv'):
                continue
            parent = (cmds.listRelatives(node, parent=True, fullPath=True) or [''])[0]
            entry = {'node': node, 'type': kind, 'parent': parent}
            try:
                entry['intermediate'] = bool(cmds.getAttr(node + '.intermediateObject'))
            except Exception:
                entry['intermediate'] = None
            if kind == 'mesh':
                try:
                    entry['vertices'] = cmds.polyEvaluate(node, vertex=True)
                    entry['faces'] = cmds.polyEvaluate(node, face=True)
                    entry['uv_sets'] = cmds.polyUVSet(node, query=True, allUVSets=True) or []
                except Exception as error:
                    entry['evaluate_error'] = str(error)
            if kind == 'nurbsCurve':
                try:
                    entry['spans'] = cmds.getAttr(node + '.spans')
                    entry['degree'] = cmds.getAttr(node + '.degree')
                    entry['form'] = cmds.getAttr(node + '.form')
                except Exception as error:
                    entry['attr_error'] = str(error)
            entry['in_connections'] = [
                src for dst in (cmds.listConnections(node, source=True, destination=False, plugs=True) or [])
                for src in [dst]][:20]
            entry['shading'] = cmds.listConnections(node, type='shadingEngine') or []
            entry['skin'] = cmds.listConnections(node, type='skinCluster') or []
            rows.append(entry)
    summary = {}
    for row in rows:
        summary[row['type']] = summary.get(row['type'], 0) + 1
    report = {'count': len(rows), 'by_type': summary, 'rows': rows}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
    print('GEOMETRY rows', len(rows), summary)


if __name__ == '__main__':
    main()
