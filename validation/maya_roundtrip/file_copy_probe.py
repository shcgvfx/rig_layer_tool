"""Find the way to save a copy of a scene without renaming it."""
import os
import shutil
import tempfile

import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds

work = tempfile.mkdtemp()
scene = os.path.join(work, "origin.ma")
cmds.file(new=True, force=True)
cmds.createNode("transform", name="probe_node")
cmds.file(rename=scene)
cmds.file(save=True, type="mayaAscii", force=True)
print("SCENE", cmds.file(query=True, sceneName=True))

copy_path = os.path.join(work, "copy.ma")
for label, flags in (("copy=True", {"copy": True}),
                     ("saveCopyAs", {"saveCopyAs": True})):
    try:
        cmds.file(copy_path, force=True, type="mayaAscii", options="v=0", **flags)
        print("TRY", label, "ok | file exists", os.path.exists(copy_path),
              "| scene now", cmds.file(query=True, sceneName=True))
    except Exception as error:
        print("TRY", label, "failed:", type(error).__name__, str(error)[:160])

print("DONE")
