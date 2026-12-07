"""Show which ik_handle rows would build a second effector on a restored scene.

    mayapy.exe ik_dup_probe.py <export_folder> <scene.ma>
"""
import sys

import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds

HERE = os.path.dirname(os.path.abspath(__file__)) if False else None
import os
HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.dirname(os.path.dirname(HERE))
for _p in (TOOL, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from rig_layers.core import store
from rig_layers.ui import registration


def resolve(ref, roots):
    if not ref:
        return ""
    root = roots.get(ref.get("root"), "")
    rel = ref.get("rel") or ""
    if root and rel:
        return root + "|" + rel
    return ref.get("name") or ""


def main():
    folder, scene_path = sys.argv[1], sys.argv[2]
    cmds.file(scene_path, open=True, force=True)
    imported, import_roots = [], {}
    for path in store.list_layer_files(folder):
        layer = store.read_layer(path)
        add, _conflicts, _unknown = registration.plan_import_roots(
            layer, dict(layer.roots) or store.roots_beside(path), import_roots)
        for key, root_path in add:
            import_roots[key] = root_path
        imported.append(layer)
    for layer in imported:
        for row in layer.rows:
            if row.kind != "ik_handle":
                continue
            structure = row.structure
            start_path = resolve(structure.get("start"), import_roots)
            end_path = resolve(structure.get("end"), import_roots)
            name = structure.get("name") or ""
            existing = cmds.ls(name, long=True) if name else []
            print("ROW", name, "| start exists", cmds.objExists(start_path),
                  "| end exists", cmds.objExists(end_path),
                  "| same", start_path == end_path,
                  "| effector stored", structure.get("effector"),
                  "| handle exists", bool(existing))
            print("     START", start_path)
            print("     END  ", end_path)
            for handle in existing or []:
                try:
                    print("     EXISTING", handle,
                          "start", cmds.ikHandle(handle, query=True, startJoint=True),
                          "end effector", cmds.ikHandle(handle, query=True, endEffector=True))
                except Exception as error:
                    print("     EXISTING query failed", error)
    print("DONE")


if __name__ == "__main__":
    main()
