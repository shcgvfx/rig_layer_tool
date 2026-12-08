"""Apply one tab at a time, the way the dialog's per-tab Apply does.

    mayapy.exe tab_apply.py <source.ma> <work_dir>

Layers are imported from files and applied tab by tab, each tab in its own run
and journal, without touching row.pose. The plan of every tab is printed first,
so the rows that point at a node another tab creates are visible before
anything is applied. The end state is compared with the source.
"""
import collections
import os
import shutil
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
from rig_layers.core import apply as apply_mod, capture as capture_mod, store
from rig_layers.core.identity import Resolver
from rig_layers.core.scene import MayaScene
from rig_layers.core.schema import Layer, referenced_root_keys, tab_for_kinds
from rig_layers.ui import registration
from rig_layers.ui.dialog import DEFAULT_KINDS



def visibility_state(nodes):
    """visibility of every node that has the attribute. The row values do not
    carry it, so this is the one thing a node count cannot show."""
    result = {}
    for node in nodes:
        try:
            if cmds.attributeQuery("visibility", node=node, exists=True):
                result[node] = cmds.getAttr(node + ".visibility")
        except Exception:
            continue
    return result


def plan_text(title, steps):
    lines = ["{}: {} step(s), dependency order".format(title, len(steps))]
    for step in steps:
        lines.append("  {:>2}/{:<2} [{}] tab {} {:20s} {:>4} row(s)  {}".format(
            step["index"], len(steps), "done" if step["done"] else "todo",
            step["tab"], step["id"], step["rows"], ", ".join(step["kinds"])))
        if step["after"]:
            lines.append("        comes after: " + ", ".join(step["after"]))
        if step["cycle"]:
            lines.append("        reference cycle with: {}; the order between them is "
                         "the list order, not a forced one".format(
                             ", ".join(step["cycle"])))
        for other, count in sorted(step["outside_rows"].items()):
            lines.append("        {} row(s) need a node from {}, which is not in "
                         "this run (already in the scene: fine; not there yet: "
                         "placeholder group or skipped)".format(count, other))
    return "\n".join(lines)


def main():
    source, work = sys.argv[1], sys.argv[2]
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work)
    copy = os.path.join(work, "scene_copy.ma")
    shutil.copy2(source, copy)
    cmds.file(copy, open=True, force=True)
    # Only the groups this scene really has. roundtrip reads the module global,
    # so the filtered list is written back before anything is snapshotted.
    groups = [path for path in rt.GROUPS if cmds.objExists(path)]
    for missing in [path for path in rt.GROUPS if path not in groups]:
        print("GROUP MISSING", missing)
    if not groups:
        raise SystemExit("no rig group from roundtrip.GROUPS exists in this scene")
    rt.GROUPS = groups
    folder = os.path.join(work, "roll_layers")
    scene = MayaScene()
    before = rt.snapshot()
    visibility_before = visibility_state(before["nodes"])

    roots = {}
    for path in groups:
        roots[registration.unique_root_key(path, roots)] = path
    resolver = Resolver(scene, roots)
    layers = []
    for key, path in roots.items():
        for tab, kinds in DEFAULT_KINDS.items():
            layer = capture_mod.capture_paths(
                scene, resolver, [path], kinds, registration.selection_layer_id(tab, key),
                tab, key, name_policy={"suffixes": {}}, profile={},
                include_descendants=True)
            if not layer.rows:
                continue
            layer.tab = tab_for_kinds(layer.kinds())
            layers.append(layer)
        # The channel state is its own layer, listed last, exactly the way
        # Register selection builds it.
        layer = capture_mod.capture_paths(
            scene, resolver, [path], ("channels",),
            registration.channels_layer_id(key), 4, key,
            name_policy={"suffixes": {}}, profile={}, include_descendants=True)
        if layer.rows:
            layer.tab = tab_for_kinds(layer.kinds())
            layers.append(layer)
        # The constraints are their own layer and require the tab 3 layer that
        # holds the IK handles, so they land after it.
        layer = capture_mod.capture_paths(
            scene, resolver, [path], ("constraint",),
            registration.constraints_layer_id(key), 3, key,
            name_policy={"suffixes": {}}, profile={}, include_descendants=True)
        if layer.rows:
            layer.tab = tab_for_kinds(layer.kinds())
            ik_id = registration.selection_layer_id(3, key)
            ik_layer = next((item for item in layers if item.id == ik_id), None)
            if ik_layer is not None and "ik_handle" in ik_layer.kinds():
                layer.requires = [ik_id]
            layers.append(layer)

    print("REGISTERED", [(item.id, item.tab, len(item.rows), item.kinds(),
                          item.requires) for item in layers])

    for layer in layers:
        export = Layer(id=layer.id, tab=layer.tab, scope=layer.scope,
                       requires=layer.requires, name_policy=layer.name_policy,
                       rows=layer.rows, note=layer.note)
        export.roots = {k: roots[k] for k in referenced_root_keys(export) if roots.get(k)}
        store.write_layer(folder, export)
        store.update_manifest(folder, export, roots)

    cmds.delete(groups)

    imported, import_roots = [], {}
    for path in store.list_layer_files(folder):
        layer = store.read_layer(path)
        add, _conflicts, _unknown = registration.plan_import_roots(
            layer, dict(layer.roots) or store.roots_beside(path), import_roots)
        for key, root_path in add:
            import_roots[key] = root_path
        imported.append(layer)
    resolver = Resolver(scene, import_roots)

    pose_on = sum(1 for layer in imported for row in layer.rows if row.pose)
    pose_off = sum(1 for layer in imported for row in layer.rows if not row.pose)
    print("IMPORTED rows", sum(len(layer.rows) for layer in imported),
          "pose on", pose_on, "pose off", pose_off)

    print(plan_text("step plan (every layer file)",
                    apply_mod.plan_steps(imported, None, [])))

    for tab in (1, 2, 3, 4):
        subset = [layer for layer in imported if layer.tab == tab]
        if not subset:
            print("TAB", tab, "no layers")
            continue
        print(plan_text("tab {} apply (this tab only)".format(tab),
                        apply_mod.plan_steps(imported, subset, [])))
        row_ids = [row.id for layer in subset for row in layer.rows if row.use]
        options = {"journal_dir": os.path.join(folder, ".rig_layers", "journals"),
                   "on_error": "skip", "create_boundary": True, "create_parents": True}
        report = apply_mod.apply_rows(scene, subset, resolver, row_ids, options)
        print("TAB {} applied {} skipped {} of {} row(s)".format(
            tab, len(report.applied), len(report.skipped), len(row_ids)))
        reasons = collections.Counter(item["status"] + " | " + item["reason"][:160]
                                      for item in report.skipped)
        for reason, count in reasons.most_common(25):
            print("   TAB SKIP", count, reason)
        for note in report.notes[:25]:
            print("   TAB NOTE", note[:220])

    after = rt.snapshot()
    rt.report("tabbed", before, after)
    rt.report_details(before, after)
    visibility_after = visibility_state(after["nodes"])
    hidden_before = sorted(node for node, value in visibility_before.items() if value == 0)
    still_hidden = [node for node in hidden_before if visibility_after.get(node) == 0]
    print("RESULT hidden before", len(hidden_before), "still hidden after",
          len(still_hidden))
    for node in hidden_before[:15]:
        print("   VISIBILITY", node, "before 0 after", visibility_after.get(node))
    print("DONE")


if __name__ == "__main__":
    main()
