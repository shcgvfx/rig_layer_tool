"""Write a snapshot of the live scene to a file, without changing the scene."""
import json
import os

import maya.cmds as cmds

GROUPS = ['|CHARACTER_RIG_GRP|SKELETON_GRP',
          '|CHARACTER_RIG_GRP|SYSTEM_GRP',
          '|CHARACTER_RIG_GRP|CONTROLS_GRP']
DG_TYPES = ('reverse', 'unitConversion', 'skinCluster', 'dagPose', 'ikHandle',
            'ikEffector', 'parentConstraint', 'pointConstraint', 'orientConstraint',
            'scaleConstraint', 'aimConstraint', 'poleVectorConstraint', 'animCurveUA',
            'multiplyDivide', 'plusMinusAverage')
TARGET = r'G:/테스트/_rig_layers_validation/live/live_snapshot.json'


def snapshot():
    nodes = {}
    for group in GROUPS:
        if not cmds.objExists(group):
            continue
        nodes[group] = cmds.nodeType(group)
        for node in cmds.listRelatives(group, allDescendents=True, fullPath=True) or []:
            nodes[node] = cmds.nodeType(node)
    matrices = {}
    for node in nodes:
        try:
            matrices[node] = cmds.xform(node, query=True, worldSpace=True, matrix=True)
        except Exception:
            pass
    plugs = []
    for node in nodes:
        try:
            attrs = cmds.listAttr(node, connectable=True) or []
        except Exception:
            continue
        for attr in attrs:
            plug = node + "." + attr
            try:
                if cmds.objExists(plug) and cmds.connectionInfo(plug, sourceFromDestination=True):
                    plugs.append(plug)
            except Exception:
                continue
    return {"scene": cmds.file(query=True, sceneName=True),
            "nodes": nodes, "matrix": matrices, "plugs": sorted(plugs),
            "dg": {t: len(cmds.ls(type=t) or []) for t in DG_TYPES}}


data = snapshot()
os.makedirs(os.path.dirname(TARGET), exist_ok=True)
with open(TARGET, "w", encoding="utf-8") as stream:
    json.dump(data, stream, ensure_ascii=False)
print("SNAPSHOT", TARGET, "nodes", len(data["nodes"]), "plugs", len(data["plugs"]))
