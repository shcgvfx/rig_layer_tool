"""Compare a saved scene with the original it was restored from.

    mayapy.exe verify_saved_scene.py <reference.ma> <target.ma>

Reads both files in one process and reports what the round trip report reports
plus the mesh shapes. Nothing is written.
"""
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
from mesh_roundtrip import compare, mesh_inventory
from rig_layers.core.scene import MayaScene


def main():
    reference_path, target_path = sys.argv[1], sys.argv[2]

    cmds.file(reference_path, open=True, force=True)
    scene = MayaScene()
    before = rt.snapshot()
    before_meshes = mesh_inventory(scene)

    cmds.file(target_path, open=True, force=True)
    scene = MayaScene()
    after = rt.snapshot()
    after_meshes = mesh_inventory(scene)

    print("TARGET", target_path)
    print("MESH transforms before", len(before_meshes), "after", len(after_meshes))
    print("MESH shapes before", sum(len(v) for v in before_meshes.values()),
          "after", sum(len(v) for v in after_meshes.values()))
    result = compare(before_meshes, after_meshes)
    print("MESH missing transforms", len(result["missing"]), "extra", len(result["extra"]),
          "problems", len(result["problems"]))
    print("MESH worst point diff", result["worst_point"],
          "worst normal diff", result["worst_normal"],
          "worst uv diff", result["worst_uv"])
    print("MESH shapes with a normal difference", len(result["normal_shapes"]),
          result["normal_shapes"][:10])
    print("MESH shapes whose normal lock differs", len(result["lock_differences"]))
    for item in result["problems"][:20]:
        print("   PROBLEM", item)
    rt.report("saved", before, after)
    print("DONE")


if __name__ == "__main__":
    main()
