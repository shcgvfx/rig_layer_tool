# rig_layer_tool

**English** | [한국어](README.ko.md)

A layer JSON tool for Maya 2027. Joints, controllers, constraints, IK handles, locators, driven keys and auxiliary meshes are exported and imported one layer at a time, and every apply can be reverted.

## Requirements and limits

Read this before the first export. The tool restores structure and pose, not the whole scene.

### Requirements

- **Maya 2027.** The launcher detects Maya 2027 only; for another version, set `MAYA_EXE`.
- **PySide6 for the dialog**, which ships with Maya 2027. The offline tests need only the standard library.
- **Windows for `rig_layer_tool.bat`.** The `rig_layers` package itself needs nothing but Maya and PySide6.
- **Reinstall the shelf button after moving the tool.** The button command stores this machine's folder path, so run `install_shelf.install()` again on another machine or after moving the folder.

### Not captured, or not restored

| Area | Limit |
|---|---|
| Values | A node row stores only `translate`, `rotate`, `scale` and `jointOrient`. The `visibility`, `rotateOrder`, `segmentScaleCompensate`, `inheritsTransform` and transform limit values travel on the `channels` layer of the same root instead. |
| Locks | A `channels` layer locks the plugs it recorded, and only ever locks: a plug the scene already locks stays locked, and a plug the layer did not record is never unlocked. Revert unlocks only what the run added. The recorded set is `translate`, `rotate`, `scale`, `jointOrient` and `visibility` with their XYZ children; a lock on a limit leaf or a custom attribute is not captured. Because a lock is never released, a second Apply reports the node rows it locked as `blocked`. |
| Constraints | Only `parentConstraint`, `pointConstraint`, `orientConstraint`, `scaleConstraint`, `aimConstraint` and `poleVectorConstraint`. Any other type is `unsupported`. |
| Animation | Driven keys only. Time-based keyframes (`animCurveTA`, `animCurveTL`, `animCurveUT`, …) are never captured and have no kind. |
| Utility nodes | Constraint nodes, `ikHandle`, `ikEffector`, `skinCluster`, `dagPose`, `objectSet`, `shadingEngine`, `unitConversion`, `timeToUnitConversion`, `time1` and every `animCurve*` are never captured as utility rows, because another row kind owns them or Maya recreates them. The bind pose is therefore not stored. |
| Mesh and skin | Not captured. Mesh rows and skin rows are out of this build; a mesh or skin row in an older file is reported and dropped on import, and the rest of the file still loads. |
| Deformers | Not captured. |
| References | Maya references are not handled. |
| Mesh normals | Points, connectivity, UV sets, hard and soft edges, shading and display are captured and restored. The stored normals are not written back and not locked: `lockVertexNormals` re-derives them and `setFaceVertexNormal` crashes this build. On a 79-shape restore the worst normal difference was 1.1e-06 and the normal lock state differed on 77 shapes. |
| Custom attributes | An attribute that has a parent or is multi (compound or array) is captured as `unsupported`, and so is an attribute without a name or type, or an enum without values. Such a row is reported `unsupported` and skipped. |
| Deleting | There is no node delete. |

### What Apply never does

- It never overwrites a destination that is locked or already driven; the row is reported and skipped.
- It never unlocks a plug behind your back. Revert is the one place that unlocks, and only a lock the run added itself.
- It never changes the scene on Export, Import, Preview or `Show plan`; only Apply, `Apply next step` and `Revert...` do.

## Layout

```
rig_layer_tool/
  README.md              this file (English)
  README.ko.md           the same document in Korean
  run.py                 entry point (Maya Script Editor, command line)
  rig_layer_tool.bat     double-click launcher
  launch.mel             start script the .bat hands to Maya
  rig_layers/            package (core, kinds, adapters, ui, shelf, profiles)
  validation/            offline tests, probes and results
  docs/                  design notes
```

## Install (run in Maya's Python tab)

```python
import sys
sys.path.insert(0, r'<rig_layer_tool folder>')
from rig_layers.shelf import install_shelf
install_shelf.install()          # adds the RigLayers button to the safe_rig_tools shelf
```

`<rig_layer_tool folder>` is the folder that holds `run.py`: the script folder this tool is set up in. It usually sits inside the Maya preferences folder, for example `.../<Maya preferences>/scripts/rig_layer_tool`. You do not have to keep that layout — any folder works as long as `sys.path` points at it.
The button command fixes `sys.path` itself, so it also works in a new session.
`install()` selects the `safe_rig_tools` tab and prints one line of result.
If a tab from an older version is still there, remove it with `install_shelf.remove_shelf(<old tab name>)`.
Use `install_shelf.status()` to see where the button is.
If the module was already imported in this session, refresh it with `importlib.reload(install_shelf)`.
To open the dialog directly:

```python
from rig_layers.ui import dialog
dialog.show()
```

## Entry points

| File | Purpose | Verified |
|---|---|---|
| `run.py` | Entry point, used from the Maya Script Editor and from the command line | every branch run |
| `rig_layer_tool.bat` | Starts Maya 2027 and opens the dialog. Takes `test` / `help` | help, test, unknown and launch argument passing |
| `launch.mel` | Start script the `.bat` hands to Maya | only the Python string inside was compiled |

### run.py

In Maya, prefer the import form: `__file__` survives, so the folder is found on its own.

```python
import sys
sys.path.insert(0, r'<rig_layer_tool folder>')
import run
run.run('install')     # add the shelf button
run.run('show')        # open the dialog
```

The `exec` form works too, but there is no `__file__`, so the folder is looked up in `RIG_LAYER_TOOL_DIR` or `sys.path`. Put `sys.path` in first or set the environment variable; the dialog opens as soon as the code runs.

```python
import sys
p = r'<rig_layer_tool folder>'
sys.path.insert(0, p)
exec(open(p + '/run.py').read())
```

Command line:

```
python rig_layer_tool/run.py selftest
python rig_layer_tool/run.py help
```

`tool_dir()` only accepts a folder that has `__version__` in `rig_layers/__init__.py` and both `core/schema.py` and `ui/dialog.py`. A disabled or half-copied folder is never picked up from `sys.path` by accident.

### Refreshing Maya after a code change

`importlib.reload` leaves the old module objects in place, so the previous code can keep running after the file on disk changed. `rig_layers.reload_tool()` drops every `rig_layers*` entry from `sys.modules` and imports again.

```python
import sys
p = r'<rig_layer_tool folder>'
if p not in sys.path: sys.path.insert(0, p)
import rig_layers
print(rig_layers.reload_tool())      # has to print rig_layers 1.1.0 from ...
from rig_layers.ui import dialog
dialog.show()
```

The dialog prints `rig_layers <version> from <folder>` at the top of the log when it opens and on every Apply. If that line is missing or shows an old version, the refresh did not happen.

### rig_layer_tool.bat

```
rig_layer_tool.bat          start Maya 2027 and open the dialog
rig_layer_tool.bat test     run the offline validation (no Maya needed)
rig_layer_tool.bat help     usage
```

- Only Maya 2027 is detected automatically. For another version, set `MAYA_EXE` yourself.
- `MAYA_EXE` has to be an executable such as `maya.exe`. Pointing it at a `.bat` makes `start` wrap it in `cmd /K`, which breaks the quoting and the script never runs.
- Keep this file CRLF. With LF the `goto` labels late in the file are not found.

## Usage

1. Pick nodes in the Outliner and press `Register selection`. If the picked nodes are not under any root, a root key is created for them and the layers are filled per kind. There is one layer per tab and the tabs are not cumulative: 1 Joint (`joint`, `transform`), 2 Joint + Controller (`controller`), 3 Locator (`locator`), 4 IK Handler (`ik_handle`), 5 Constraint (`constraint`), 6 Driven Key (`driven_key`). Each root also gets three auxiliary layers on the last tab (`S6_<root>_connections`, `S6_<root>_utility`, `S6_<root>_channels`): attribute connections, utility nodes, and transform limits, locks, visibility, rotate order and the transform switches. The constraint layer (tab 5) requires that root's IK layer (tab 4) whenever that layer holds IK handles, so the constraints are applied after the handles they drive. Mesh and skin are not captured.
   Untick `Register selection with its children` to capture only the picked nodes; keep it ticked to capture everything below them.
2. Add root keys (skeleton, system, controls, envelop) by hand or load a profile, then bring exported JSON layers back with `Import layers...`.
   `Import layers...` takes several JSON files at once from the file dialog. They are read in the order picked, and a file that cannot be read is reported and skipped. The root mapping a layer file carries (`roots`) is taken from the file, or from the `manifest.json` beside it for older files, and only keys missing from the root table are added. Moving a file on its own loses its roots, so move `manifest.json` with it.
3. Pick layers and rows with the checkboxes. The `Delete` key only takes a row off the staged list (the scene does not change).
4. `Preview` shows the status and the reason.
5. `Apply` applies. One apply = one undo.

`Export checked` / `Export all` / `Export layer` ask for a folder when pressed. The chosen folder is used for that export only; the `Journal & backup folder` field (where Apply keeps its journals and the scene backup) is left alone. Cancelling writes nothing, and the chooser starts at the folder the last export went to. `Export checked` writes the layers ticked in the tree and the rows whose `Use` is on, `Export all` writes everything regardless of ticks, and `Export layer` writes the one layer selected in the current tab.

With `Create missing boundary parents` on, a boundary group outside every root that is not in the scene is created by Apply as an empty transform and recorded in the journal. `Revert...` removes it again.

`Create missing parent groups` does the same for parent groups inside a root. Without it, every row under a parent group that no row creates (common when only part of the layers were imported) would be blocked. A group that already exists is left alone.

A node that already exists gets its values updated; a node that does not is created. When there is no exact relative path, a node is looked up by leaf name inside the same root, but if that node is not under the expected parent it is treated as a different node: it is not reused, and a new node is created at the exact path. That is what keeps a rig with the same name at two depths from moving the wrong node. Even so, if a reparent target is its own child, the row is reported `blocked` and skipped (the whole transaction is not rolled back).

The apply order is sorted per row, not per layer. Parents and referenced targets are created first, so layers that reference each other (a controller and the joint under it) apply in one run. The `channels` rows always come last: they lock plugs, so they have to land after every row that still writes to one.

Only rows whose `Pose` box is ticked get their TRS and jointOrient values applied. With it off, only the structure is applied and the pose stays as it is.

## Releasing and restoring constraints

Two buttons stop the checked constraint rows from driving, and neither deletes anything:

- `Release (zero)` writes every target weight of each constraint to 0. The constraint node and its outputs stay connected.
- `Release (disconnect)` takes the constraint outputs off the nodes they drive. The weights stay as they are.

Move the joints and controllers, then press `Restore constraints` to bring the same nodes back. One button covers both modes, because the release journal records which one it was.

- Only rows of a ticked layer whose kind is `constraint` and whose `Use` box is ticked are touched, so one constraint can be released on its own.
- A row whose ref does not resolve to a constraint node in this scene is reported and left alone, never guessed at.
- A weight another node drives cannot be written, so `Release (zero)` cuts that driving connection first and `Restore constraints` reconnects it after putting the value back.
- A constraint with no target and no output has nothing to release; it is reported and skipped.
- A constraint that is already released is reported as such and left alone, so a second press says "already released" instead of writing a second journal.
- A pole vector constraint belongs to its IK handle row, not to a `constraint` row, so it is not released here.
- The release is journalled like an apply, so `Restore constraints` works after a crash or a file reload.
- `Restore constraints` reverts the newest release that has not been reverted yet; press it again to walk back to the one before it. The record `Apply next step` keeps is left alone.
- Every op is recorded before the scene changes. A write that then fails leaves an op the scene does not show, so `Restore constraints` reports the mismatch and offers to force it.

## Recovery

- Every change is written to a journal (JSONL) before it is applied. `Revert...` plays that journal back in reverse.
- It works after a crash, a file reload or a lost undo stack.
- A journal that was already reverted cannot be reverted again. If the scene no longer matches the journal, a force confirmation is asked.
- An exception during apply marks that row `blocked` and skips it; the remaining rows are still applied.
  Untick `Skip rows that fail instead of rolling back` (`on_error='rollback'`) to roll the whole transaction back instead.
- `Save a scene copy before Apply` writes a copy of the scene before applying (needs Maya write access).
- There is no node delete. Recovery is the hardest part, so it was left out on purpose.

## Validation

```
python rig_layer_tool/validation/test_rig_layers_offline.py
python rig_layer_tool/run.py selftest
rig_layer_tool.bat test
python rig_layer_tool/validation/analyze_layer_order.py <layer folder>
```

183 offline tests (149 in `test_rig_layers_offline.py`, 34 in `test_rig_layers_dependencies.py`) check capture, apply, journal and revert against a fake scene.
`analyze_layer_order.py` reads an exported layer folder read-only and reports the roots to restore on import, the row order and the references between layers.
`probe_ik_in_ma.py` parses an ASCII `.ma` read-only and prints, per IK handle, the start joint, the end effector and that effector's parent.
`probe_ma_lines.py` shows the original lines in a `.ma` that contain a given name.
Results are written to `validation/results/rig_layers_offline.json`.

`test_rig_layers_dialog.py` needs PySide6, so it is not part of `run.py selftest`. Run it with Maya 2027's own Python (`mayapy.exe` in the Maya `bin` folder); it builds the dialog offscreen against synthetic layers and needs no scene:

```
mayapy.exe rig_layer_tool/validation/test_rig_layers_dialog.py
```

66 tests cover the button set, the tree and row columns, the export folder chooser (including a cancelled chooser and the untouched `Journal & backup folder` field), the plan text, the Apply guard conditions, the import root handling, and both release modes with their restore against a fake scene. Results are written to `validation/results/rig_layers_dialog.json`.

### An IK handle whose end joint is the start joint

A rig can hold a handle whose start joint and end joint are the same (the end effector is a child of the start joint).
Maya then fails with `<start joint> is not an ancestor of effector<n>` when a joint is passed to `endEffector`, and that one exception rolled the whole run back. Apply creates an `ikEffector` under the end joint first and passes that node as `endEffector`. The effector it creates is recorded in the journal, so Revert removes it too.
If the end joint is not under the start joint, the row is reported `blocked` instead of raising, and only that row is skipped.

The launchers were verified up to the offline path.

- `run.py`: `help` 0, `selftest` 0 (183 pass), `show` / `install` / `uninstall` / no argument 2 (needs Maya), unknown command 2. Folder lookup was checked in the order `__file__`, `RIG_LAYER_TOOL_DIR`, `sys.path`.
- `rig_layer_tool.bat`: `help` 0, `test` 0, unknown argument 2. Given a failing python it returns that exit code unchanged (7 was checked). The launch branch was checked with a stub `MAYA_EXE` up to `start` passing `-script "<tool>\launch.mel"` exactly.

**`install_shelf.install()`, `run.py show` / `install` / `uninstall`, `reload_tool()` and the `.bat` → `launch.mel` start path were only exercised offline or against a stub `MAYA_EXE`.** The capture, apply and revert path was run in real Maya. `validation/maya_roundtrip/tab_apply.py` deletes the three groups of a rig and applies the layers tab by tab, now including the `channels` and `constraints` layers: 15 layer files, 1118 rows (337 / 76 / 261 / 444 per tab), 0 skipped, no missing or extra node, no type mismatch, worst matrix difference 2.2e-09, 1791 driven plugs with 0 broken, skin weights unchanged, 2 of 2 driven keys and 85 of 85 constraints restored, and the 25 hidden nodes still hidden. Every constraints layer was applied after the tab 3 layer that holds its IK handles. A live run restored the 79 mesh shapes with no missing or extra shape and no point or UV difference; the worst normal difference was 1.1e-06, and the normal lock state differs on 77 shapes.

**The `channels` layer is no longer offline only.** The round trip above captured, applied and compared a live rig with `channels` layers in it (427 channel rows). `validation/maya_roundtrip/release_restore.py` runs both release modes and `Restore constraints` against the same rig through the shipped dialog methods, with only the Qt parts replaced: 81 constraint rows in 3 layers resolved with no row left out, and 5 of them reported as having nothing to release. `Release (zero)` wrote every weight to 0 and cut all 28 driven weights across 16 constraints while leaving the outputs connected; `Release (disconnect)` took 378 outputs off and left every weight alone. In both modes the destination of a probed constraint stopped following its target while released and followed it again after the restore, every weight and every connection came back exactly, the worst matrix difference after the restore was 0.0, every node was kept, and the release journal was marked reverted. The row tables and `refresh()` were stubbed in that run and every row was ticked, so the `Use` filter and the Qt button wiring are covered by the dialog suite instead. The 4 pole vector constraints of that rig belong to IK handle rows, so this run does not cover them.
