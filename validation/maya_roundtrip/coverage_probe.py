"""Measure what the layer rows do not carry, on a real scene.

    mayapy.exe coverage_probe.py <source.ma>

Read-only. Prints counts, not node lists, so the answer to "does this restore
everything Maya can do" rests on the scene instead of on the source code.
"""
import collections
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
from rig_layers.core.kinds import nodes as nodes_kind
from rig_layers.core.kinds import utility as utility_kind
from rig_layers.core.scene import CONSTRAINT_TYPES

GROUPS = rt.GROUPS


def main():
    cmds.file(sys.argv[1], open=True, force=True)
    inside = []
    for group in GROUPS:
        inside.append(group)
        inside.extend(cmds.listRelatives(group, allDescendents=True, fullPath=True) or [])

    hidden = [node for node in inside
              if cmds.attributeQuery("visibility", node=node, exists=True)
              and cmds.getAttr(node + ".visibility") == 0]
    hidden_types = collections.Counter(cmds.nodeType(node) for node in hidden)
    print("COVERAGE nodes inside the roots", len(inside))
    print("COVERAGE visibility 0 (never restored: VALUE_ATTRS has no visibility)",
          len(hidden), dict(hidden_types))
    for node in hidden[:10]:
        print("   HIDDEN", node)

    unsupported_attrs = collections.Counter()
    for node in inside:
        for attr in cmds.listAttr(node, userDefined=True) or []:
            plug = node + "." + attr
            if (cmds.attributeQuery(attr, node=node, listParent=True)
                    or cmds.attributeQuery(attr, node=node, multi=True)):
                unsupported_attrs[attr] += 1
    print("COVERAGE user attrs that block their row (multi or compound)",
          sum(unsupported_attrs.values()))
    for attr, count in unsupported_attrs.most_common(10):
        print("   USERATTR", count, attr)

    constraint_types = collections.Counter()
    for kind in ("parentConstraint", "pointConstraint", "orientConstraint",
                 "scaleConstraint", "aimConstraint", "poleVectorConstraint",
                 "geometryConstraint", "normalConstraint", "tangentConstraint",
                 "pointOnPolyConstraint"):
        found = cmds.ls(type=kind) or []
        if found:
            constraint_types[kind] = len(found)
    unsupported = {kind: count for kind, count in constraint_types.items()
                   if kind not in CONSTRAINT_TYPES}
    print("COVERAGE constraint nodes by type", dict(constraint_types))
    print("COVERAGE constraint types the tool does not support", unsupported)

    time_curves = []
    for kind in ("animCurveTL", "animCurveTA", "animCurveTT", "animCurveTU"):
        time_curves.extend(cmds.ls(type=kind) or [])
    print("COVERAGE time based anim curves (no row kind restores them)",
          len(time_curves))
    for curve in time_curves[:10]:
        print("   TIMECURVE", curve)

    deformers = collections.Counter()
    for kind in ("blendShape", "lattice", "cluster", "deltaMush", "tension",
                 "wire", "wrap", "shrinkWrap", "proxWrap", "jiggle", "softMod",
                 "nonLinear"):
        found = cmds.ls(type=kind) or []
        if found:
            deformers[kind] = len(found)
    print("COVERAGE deformers other than skinCluster (not captured)",
          dict(deformers))

    sets = []
    for node_set in cmds.ls(type="objectSet") or []:
        members = cmds.sets(node_set, query=True) or []
        if any(cmds.ls(member, long=True) and
               any((cmds.ls(member, long=True)[0] or "").startswith(group)
                   for group in GROUPS) for member in members):
            sets.append(node_set)
    print("COVERAGE object sets holding rig nodes (never captured)", len(sets))
    for node_set in sets[:10]:
        print("   SET", node_set)

    locked = collections.Counter()
    for node in inside:
        for attr in nodes_kind.VALUE_ATTRS.get("transform", ()):
            plug = node + "." + attr
            if cmds.objExists(plug) and cmds.getAttr(plug, lock=True):
                locked[attr] += 1
    print("COVERAGE locked transform attrs (a row that would set them is blocked)",
          dict(locked))

    outside = [node for node in (cmds.ls(dependencyNodes=True, long=True) or [])
               if not any(node.startswith(group) for group in GROUPS)]
    skipped = collections.Counter()
    vector_types = collections.Counter()
    vector_attrs = 0
    for node in outside:
        try:
            node_type = cmds.nodeType(node)
        except Exception:
            continue
        if node_type in utility_kind.SKIP_TYPES:
            skipped[node_type] += 1
            continue
        for attr in cmds.listAttr(node, scalar=True, unlocked=True, settable=True) or []:
            plug = node + "." + attr
            try:
                if cmds.connectionInfo(plug, sourceFromDestination=True):
                    continue
                value = cmds.getAttr(plug)
            except Exception:
                # listAttr can name a plug this build cannot query.
                continue
            if isinstance(value, (list, tuple)):
                vector_attrs += 1
                vector_types[node_type] += 1
    print("COVERAGE examples of a dropped vector attr:")
    shown = 0
    for node in outside:
        if shown >= 8:
            break
        try:
            node_type = cmds.nodeType(node)
        except Exception:
            continue
        if node_type in utility_kind.SKIP_TYPES:
            continue
        for attr in cmds.listAttr(node, scalar=True, unlocked=True, settable=True) or []:
            plug = node + "." + attr
            try:
                if cmds.connectionInfo(plug, sourceFromDestination=True):
                    continue
                value = cmds.getAttr(plug)
            except Exception:
                continue
            if isinstance(value, (list, tuple)):
                print("   VECTORATTR", node_type, plug, repr(value)[:60])
                shown += 1
                break
    print("COVERAGE dependency nodes outside the roots", len(outside))
    print("COVERAGE of those, types utility rows never capture", dict(skipped))
    print("COVERAGE utility attrs dropped because the value is a vector", vector_attrs,
          dict(vector_types))

    references = cmds.file(query=True, reference=True) or []
    print("COVERAGE references in the scene", len(references))
    print("DONE")


if __name__ == "__main__":
    main()
