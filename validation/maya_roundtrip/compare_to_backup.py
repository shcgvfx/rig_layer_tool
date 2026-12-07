"""Compare a live snapshot with the backup scene the round trip started from.

    mayapy.exe compare_to_backup.py <backup.ma> <live_snapshot.json>
"""
import json
import os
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
            'multiplyDivide', 'plusMinusAverage')
TOLERANCE = 1e-4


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
    return {"nodes": nodes, "matrix": matrices, "plugs": sorted(plugs),
            "dg": {t: len(cmds.ls(type=t) or []) for t in DG_TYPES}}


def main():
    backup, live_path = sys.argv[1], sys.argv[2]
    cmds.file(backup, open=True, force=True)
    before = snapshot()
    with open(live_path, "r", encoding="utf-8") as stream:
        live = json.load(stream)
    print("BACKUP nodes", len(before["nodes"]), "LIVE nodes", len(live["nodes"]))

    missing = sorted(set(before["nodes"]) - set(live["nodes"]))
    extra = sorted(set(live["nodes"]) - set(before["nodes"]))
    geometry = [n for n in missing if before["nodes"][n] in ("mesh", "nurbsCurve")]
    other = [n for n in missing if before["nodes"][n] not in ("mesh", "nurbsCurve")]
    typed = [n for n in set(before["nodes"]) & set(live["nodes"])
             if before["nodes"][n] != live["nodes"][n]]
    print("RESULT missing", len(missing), "geometry", len(geometry), "other", len(other),
          "extra", len(extra), "type mismatch", len(typed))
    for node in other[:20]:
        print("   MISSING", node, before["nodes"][node])
    for node in extra[:20]:
        print("   EXTRA", node, live["nodes"][node])

    moved, worst, compared = [], 0.0, 0
    for node, matrix in before["matrix"].items():
        restored = live["matrix"].get(node)
        if not restored:
            continue
        compared += 1
        diff = max(abs(a - b) for a, b in zip(matrix, restored))
        worst = max(worst, diff)
        if diff > TOLERANCE:
            moved.append((diff, node))
    moved.sort(reverse=True)
    print("RESULT worst matrix diff", worst)
    print("RESULT misplaced", len(moved), "of", compared)
    for diff, node in moved[:20]:
        print("   MOVED", round(diff, 4), node)

    live_plugs = set(live["plugs"])
    broken = [p for p in before["plugs"]
              if p.rsplit(".", 1)[0] in live["nodes"] and p not in live_plugs]
    print("RESULT driven plugs before", len(before["plugs"]), "broken after", len(broken))
    for plug in broken[:20]:
        print("   UNCONNECTED", plug)
    print("RESULT dg before", before["dg"])
    print("RESULT dg after ", live["dg"])
    print("RESULT dg differences", {t: (before["dg"][t], live["dg"][t])
                                    for t in DG_TYPES if before["dg"][t] != live["dg"][t]})
    print("DONE")


if __name__ == '__main__':
    main()
