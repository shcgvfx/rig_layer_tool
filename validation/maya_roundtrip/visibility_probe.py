"""Why are the hidden nodes still hidden after a restore?

    mayapy.exe visibility_probe.py <source.ma>

Read-only. For every node inside the roots whose visibility is off, report
whether the attribute is driven and whether an ancestor is hidden, because a
row stores no visibility value.
"""
import collections
import os
import sys

import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.dirname(os.path.dirname(HERE))
for _p in (TOOL, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import roundtrip as rt

GROUPS = rt.GROUPS


def main():
    cmds.file(sys.argv[1], open=True, force=True)
    inside = []
    for group in GROUPS:
        inside.append(group)
        inside.extend(cmds.listRelatives(group, allDescendents=True, fullPath=True) or [])
    hidden = [node for node in inside
              if cmds.attributeQuery("visibility", node=node, exists=True)
              and cmds.getAttr(node + ".visibility") == 0]
    driven = 0
    ancestor_hidden = 0
    plain = []
    for node in hidden:
        source = cmds.connectionInfo(node + ".visibility", sourceFromDestination=True) or ""
        parent = (cmds.listRelatives(node, parent=True, fullPath=True) or [""])[0]
        parent_hidden = bool(parent) and cmds.getAttr(parent + ".visibility") == 0
        if source:
            driven += 1
        elif parent_hidden:
            ancestor_hidden += 1
        else:
            plain.append(node)
    print("HIDDEN total", len(hidden), "driven", driven,
          "parent hidden", ancestor_hidden, "plain", len(plain))
    for node in hidden[:25]:
        source = cmds.connectionInfo(node + ".visibility", sourceFromDestination=True) or ""
        parent = (cmds.listRelatives(node, parent=True, fullPath=True) or [""])[0]
        parent_hidden = bool(parent) and cmds.getAttr(parent + ".visibility") == 0
        print("   ", cmds.nodeType(node), "| driven by", source or "-",
              "| parent hidden", parent_hidden, "|", node)
    print("PLAIN", plain[:10])
    print("DONE")


if __name__ == "__main__":
    main()
