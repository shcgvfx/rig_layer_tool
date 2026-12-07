"""List the file command flags that can save a copy without renaming the scene."""
import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds

doc = cmds.file.__doc__ or ""
lines = [line.strip() for line in doc.splitlines() if line.strip()]
hits = [line for line in lines if "copy" in line.lower() or "rename" in line.lower()
        or "save" in line.lower()]
for line in hits:
    print("FLAG", line)
print("TOTAL", len(lines))
