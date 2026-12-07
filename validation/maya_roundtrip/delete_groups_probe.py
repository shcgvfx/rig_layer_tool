"""What survives deleting the three groups.

    mayapy.exe delete_groups_probe.py <scene.ma>
"""
import shutil
import sys
import os

import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds

GROUPS = ["SKELETON_GRP", "SYSTEM_GRP", "CONTROLS_GRP"]


def main():
    source = sys.argv[1]
    work = os.path.join(os.path.dirname(source), "_delete_probe.ma")
    shutil.copy2(source, work)
    cmds.file(work, open=True, force=True)
    before = cmds.ls(type="ikHandle", long=True) or []
    print("IK HANDLES before", len(before))
    for node in before:
        print("   ", node)
    cmds.delete(GROUPS)
    after = cmds.ls(type="ikHandle", long=True) or []
    print("IK HANDLES after delete", len(after))
    for node in after:
        start = ""
        try:
            start = cmds.ikHandle(node, query=True, startJoint=True) or ""
        except Exception as error:
            start = "query failed: {}".format(error)
        print("   ", node, "| start", start, "| start exists", cmds.objExists(start) if start else False)
    constraints = cmds.ls(type=["pointConstraint", "orientConstraint", "parentConstraint",
                               "poleVectorConstraint"], long=True) or []
    print("CONSTRAINTS after delete", len(constraints))
    for node in constraints[:20]:
        print("   ", node)
    print("DONE")


if __name__ == "__main__":
    main()
