"""Check that Export All writes a backup without renaming the scene."""
import os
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
cmds.setAttr("probe_node.tx", 3.0)
print("MODIFIED", cmds.file(query=True, modified=True))

backup = os.path.join(work, "backup_export.ma")
try:
    cmds.file(backup, force=True, type="mayaAscii", options="v=0",
              preserveReferences=True, exportAll=True)
    print("EXPORT ok | exists", os.path.exists(backup),
          "| size", os.path.getsize(backup) if os.path.exists(backup) else 0,
          "| scene now", cmds.file(query=True, sceneName=True),
          "| modified", cmds.file(query=True, modified=True))
except Exception as error:
    print("EXPORT failed:", type(error).__name__, str(error)[:200])
print("DONE")
