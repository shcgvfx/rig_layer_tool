"""Show what the existing spine constraints in a scene drive.

    mayapy.exe constraint_dup_probe.py <scene.ma>
"""
import sys

import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds

NAMES = ["M_spine_low_FK_jnt_orientConstraint1", "M_spine_low_FK_jnt_pointConstraint1",
         "M_spine_mid_FK_jnt_orientConstraint1", "M_spine_mid_FK_jnt_pointConstraint1",
         "M_spine_middle_FK_placement_orientConstraint1",
         "M_spine_low_FK_jnt_orientConstraint2", "M_spine_low_FK_jnt_pointConstraint2"]


def main():
    scene = sys.argv[1]
    cmds.file(scene, open=True, force=True)
    for name in NAMES:
        found = cmds.ls(name, long=True) or []
        if not found:
            print("MISSING", name)
            continue
        for path in found:
            parent = cmds.listRelatives(path, parent=True, fullPath=True) or [""]
            targets = cmds.listConnections(path + ".target", source=True, destination=False) or []
            outs = []
            for attr in ("constraintTranslateX", "constraintTranslateY", "constraintTranslateZ",
                         "constraintRotateX", "constraintRotateY", "constraintRotateZ"):
                plug = path + "." + attr
                if cmds.objExists(plug):
                    dst = cmds.listConnections(plug, source=False, destination=True, plugs=True) or []
                    outs.append((attr, dst))
            print("NODE", path, "| parent", parent[0], "| targets", targets)
            for attr, dst in outs:
                print("    OUT", attr, "->", dst)
    for joint in ("M_spine_low_FK_jnt", "M_spine_mid_FK_jnt", "M_spine_middle_FK_placement"):
        paths = cmds.ls(joint, long=True) or []
        for path in paths:
            for attr in ("translateX", "translateY", "translateZ", "rotateX", "rotateY", "rotateZ"):
                plug = path + "." + attr
                if cmds.objExists(plug):
                    src = cmds.listConnections(plug, source=True, destination=False, plugs=True) or []
                    if src:
                        print("DRIVEN", plug, "<-", src)
    print("DONE")


if __name__ == "__main__":
    main()
