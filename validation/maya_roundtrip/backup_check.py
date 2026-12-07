"""Check that the Export All backup is a usable rollback point."""
import sys

import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds

GROUPS = ["SKELETON_GRP", "SYSTEM_GRP", "CONTROLS_GRP"]


def main():
    cmds.file(sys.argv[1], open=True, force=True)
    print("SCENE", cmds.file(query=True, sceneName=True))
    total = 0
    shapes = 0
    for group in GROUPS:
        if not cmds.objExists(group):
            print("GROUP", group, "missing")
            continue
        listed = cmds.listRelatives(group, allDescendents=True, fullPath=True) or []
        total += len(listed)
        for node in listed:
            if cmds.nodeType(node) != "transform":
                continue
            for kid in cmds.listRelatives(node, shapes=True, fullPath=True) or []:
                if cmds.nodeType(kid) == "mesh":
                    shapes += 1
        print("GROUP", group, len(listed))
    print("TOTAL NODES", total, "MESH SHAPES", shapes)
    try:
        refs = cmds.file(query=True, reference=True) or []
    except Exception as error:
        refs = ["query failed: {}".format(error)]
    print("REFERENCES", len(refs), refs[:5])
    print("DONE")


if __name__ == "__main__":
    main()
