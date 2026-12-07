"""Count every animCurve type in the scene, and whether its input is time."""
import os
import sys

import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds

def main():
    cmds.file(sys.argv[1], open=True, force=True)
    for kind in ("animCurveTL", "animCurveTA", "animCurveTT", "animCurveTU",
                 "animCurveUL", "animCurveUA", "animCurveUU", "animCurveUT"):
        nodes = cmds.ls(type=kind) or []
        print("CURVE", kind, len(nodes))
        for node in nodes[:5]:
            driven = (cmds.listConnections(node + ".output", source=False,
                                          destination=True, plugs=True) or [""])[0]
            driver = (cmds.listConnections(node + ".input", source=True,
                                          destination=False, plugs=True) or [""])[0]
            print("   ", node, "| driver", driver, "| driven", driven)
    print("DONE")


if __name__ == "__main__":
    main()
