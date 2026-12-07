"""Real-Maya round trip for the three rig groups.

Register selection (staged by tab depth) -> export JSON -> delete the three
groups -> import layers -> apply stage by stage. Run with mayapy:

    mayapy.exe roundtrip.py <source.ma> <work_dir>

Mesh geometry is deliberately not exported, so aux mesh shapes are expected to
be missing; everything else has to come back.
"""
import collections
import os
import shutil
import sys
import time

import maya.standalone
maya.standalone.initialize(name='python')
import maya.cmds as cmds

TOOL = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if TOOL not in sys.path:
    sys.path.insert(0, TOOL)

from rig_layers.core import apply as apply_mod, capture as capture_mod, store
from rig_layers.core.identity import Resolver
from rig_layers.core.scene import MayaScene
from rig_layers.core.schema import Layer, referenced_root_keys, tab_for_kinds
from rig_layers.ui import registration
from rig_layers.ui.dialog import DEFAULT_KINDS

GROUPS = ['|CHARACTER_RIG_GRP|SKELETON_GRP',
          '|CHARACTER_RIG_GRP|SYSTEM_GRP',
          '|CHARACTER_RIG_GRP|CONTROLS_GRP']
DG_TYPES = ('reverse', 'unitConversion', 'skinCluster', 'dagPose', 'ikHandle',
            'ikEffector', 'parentConstraint', 'pointConstraint', 'orientConstraint',
            'scaleConstraint', 'aimConstraint', 'poleVectorConstraint', 'animCurveUA',
            'animCurveUL', 'animCurveUU', 'multiplyDivide', 'plusMinusAverage')
# Mesh shapes are carried by the mesh row of their transform, so a missing
# one is a real gap.
GEOMETRY_TYPES = ()


def group_nodes():
    nodes = {}
    for group in GROUPS:
        nodes[group] = cmds.nodeType(group)
        for node in cmds.listRelatives(group, allDescendents=True, fullPath=True) or []:
            nodes[node] = cmds.nodeType(node)
    return nodes


def matrices(nodes):
    result = {}
    for node in nodes:
        try:
            result[node] = cmds.xform(node, query=True, worldSpace=True, matrix=True)
        except Exception:
            pass
    return result


def driven_plugs(nodes):
    """Destination plugs that carry a real incoming connection."""
    result = set()
    for node in nodes:
        try:
            attrs = cmds.listAttr(node, connectable=True) or []
        except Exception:
            continue
        for attr in attrs:
            plug = node + '.' + attr
            try:
                if not cmds.objExists(plug):
                    continue
                source = cmds.connectionInfo(plug, sourceFromDestination=True) or ''
            except Exception:
                continue
            if source:
                result.add(plug)
    return result


def _flatten(values):
    result = []
    for item in values:
        if isinstance(item, (list, tuple)):
            result.extend(_flatten(item))
        else:
            result.append(float(item))
    return result


def _long(name):
    return (cmds.ls(name, long=True) or [name])[0]


def skin_state():
    result = {}
    for cluster in cmds.ls(type='skinCluster') or []:
        geometry = cmds.skinCluster(cluster, query=True, geometry=True) or []
        influences = []
        for index in cmds.getAttr(cluster + '.matrix', multiIndices=True) or []:
            found = cmds.listConnections('{}.matrix[{}]'.format(cluster, index),
                                         source=True, destination=False) or []
            influences.append(_long(found[0]) if found else '')
        weights = []
        for index in cmds.getAttr(cluster + '.weightList', multiIndices=True) or []:
            values = cmds.getAttr('{}.weightList[{}].weights'.format(cluster, index))
            weights.append(_flatten(values or []))
        result[cluster] = {'geometry': [_long(item) for item in geometry],
                           'influences': influences, 'weights': weights}
    return result


def curve_state():
    # The adapter resolves MFnAnimCurve itself, so the harness keeps working on
    # a build that aliases maya.api.OpenMayaAnim to OpenMaya.
    scene = MayaScene()
    function_class = scene._anim_curve_class()
    result = {}
    for curve in cmds.ls(type=('animCurveUA', 'animCurveUL', 'animCurveUU')) or []:
        selection = scene.om.MSelectionList()
        selection.add(curve)
        function_set = function_class(selection.getDependNode(0))
        keys = [(round(float(function_set.input(index)), 6),
                 round(float(function_set.value(index)), 6))
                for index in range(function_set.numKeys)]
        driven = (cmds.listConnections(curve + '.output', source=False,
                                       destination=True, plugs=True) or [''])[0]
        node, _, attr = driven.rpartition('.')
        result[_long(node) + '.' + attr if node else curve] = {
            'name': curve, 'type': cmds.nodeType(curve), 'keys': keys,
            'pre': cmds.getAttr(curve + '.preInfinity'),
            'post': cmds.getAttr(curve + '.postInfinity')}
    return result


def constraint_state():
    result = {}
    for kind in ('parentConstraint', 'pointConstraint', 'orientConstraint',
                 'scaleConstraint', 'aimConstraint', 'poleVectorConstraint'):
        for node in cmds.ls(type=kind) or []:
            destinations = []
            for channel in ('constraintTranslate', 'constraintRotate',
                            'constraintScale'):
                for axis in 'XYZ':
                    plug = node + '.' + channel + axis
                    if not cmds.objExists(plug):
                        continue
                    for item in cmds.listConnections(
                            plug, source=False, destination=True, plugs=True) or []:
                        target = _long(item.rsplit('.', 1)[0])
                        if target not in destinations:
                            destinations.append(target)
            result[_long(node)] = {
                'type': kind,
                'parent': (cmds.listRelatives(node, parent=True, fullPath=True)
                           or [''])[0],
                'destinations': sorted(destinations)}
    return result


def snapshot():
    nodes = group_nodes()
    return {'nodes': nodes, 'matrix': matrices(nodes), 'plugs': driven_plugs(nodes),
            'dg': {t: len(cmds.ls(type=t) or []) for t in DG_TYPES},
            'skin': skin_state(), 'curves': curve_state(),
            'constraints': constraint_state()}


def report(label, before, after):
    before_nodes, after_nodes = before['nodes'], after['nodes']
    missing = sorted(set(before_nodes) - set(after_nodes))
    extra = sorted(set(after_nodes) - set(before_nodes))
    geometry = [n for n in missing if before_nodes[n] in GEOMETRY_TYPES]
    other = [n for n in missing if before_nodes[n] not in GEOMETRY_TYPES]
    print('RESULT', label, 'missing', len(missing), 'of which geometry', len(geometry),
          'other', len(other), 'extra', len(extra))
    for node in other[:30]:
        print('   MISSING', node, before_nodes[node])
    for node in extra[:30]:
        print('   EXTRA', node, after_nodes[node])
    typed = [n for n in set(before_nodes) & set(after_nodes)
             if before_nodes[n] != after_nodes[n]]
    print('RESULT type mismatch', len(typed))
    worst, worst_node = 0.0, ''
    for node in set(before_nodes) & set(after_nodes):
        a, b = before['matrix'].get(node), after['matrix'].get(node)
        if not a or not b:
            continue
        diff = max(abs(x - y) for x, y in zip(a, b))
        if diff > worst:
            worst, worst_node = diff, node
    print('RESULT worst matrix diff', worst, worst_node)
    broken = []
    for plug in before['plugs']:
        node = plug.rsplit('.', 1)[0]
        if node not in after_nodes:
            continue
        if not (cmds.connectionInfo(plug, sourceFromDestination=True) or ''):
            broken.append(plug)
    print('RESULT driven plugs before', len(before['plugs']), 'broken after', len(broken))
    for plug in sorted(broken)[:40]:
        print('   UNCONNECTED', plug)
    print('RESULT dg before', before['dg'])
    print('RESULT dg after ', after['dg'])


def report_details(before, after):
    """Compare what a node count cannot see: weights, keys and wiring."""
    skin_before, skin_after = before['skin'], after['skin']
    worst_weight, worst_cluster = 0.0, ''
    for cluster, info in skin_before.items():
        restored = skin_after.get(cluster)
        if not restored:
            continue
        for left, right in zip(info['weights'], restored['weights']):
            for a, b in zip(left, right):
                if abs(a - b) > worst_weight:
                    worst_weight, worst_cluster = abs(a - b), cluster
    print('RESULT skin clusters before', len(skin_before), 'after', len(skin_after),
          'worst weight diff', worst_weight, worst_cluster)
    for cluster, info in skin_before.items():
        restored = skin_after.get(cluster)
        if not restored:
            print('   SKIN missing', cluster)
            continue
        if info['influences'] != restored['influences']:
            print('   SKIN influences differ', cluster)
        if len(info['weights']) != len(restored['weights']):
            print('   SKIN weight rows differ', cluster,
                  len(info['weights']), len(restored['weights']))

    curves_before, curves_after = before['curves'], after['curves']
    mismatched = []
    for driven, info in curves_before.items():
        restored = curves_after.get(driven)
        if not restored:
            mismatched.append('missing curve for ' + driven)
            continue
        if restored['type'] != info['type']:
            mismatched.append('type {} -> {}'.format(info['type'], restored['type']))
        if restored['keys'] != info['keys']:
            mismatched.append('keys {} -> {}'.format(info['keys'], restored['keys']))
        if (restored['pre'], restored['post']) != (info['pre'], info['post']):
            mismatched.append('infinity {} -> {}'.format(
                (info['pre'], info['post']), (restored['pre'], restored['post'])))
    extra = sorted(set(curves_after) - set(curves_before))
    print('RESULT driven keys before', len(curves_before), 'after', len(curves_after),
          'mismatched', len(mismatched), 'extra', len(extra))
    for item in mismatched[:20]:
        print('   CURVE', item)
    for item in extra[:20]:
        print('   CURVE extra', item)

    constraints_before, constraints_after = before['constraints'], after['constraints']
    wrong = []
    for node, info in constraints_before.items():
        restored = constraints_after.get(node)
        if not restored:
            wrong.append('missing ' + node)
            continue
        if restored['parent'] != info['parent']:
            wrong.append('parent {} -> {}'.format(info['parent'], restored['parent']))
        if restored['destinations'] != info['destinations']:
            wrong.append('destinations {} -> {}'.format(info['destinations'],
                                                      restored['destinations']))
    print('RESULT constraints before', len(constraints_before), 'after',
          len(constraints_after), 'mismatched', len(wrong))
    for item in wrong[:20]:
        print('   CONSTRAINT', item)


def roundtrip(source, work, label='roundtrip'):
    """Register, export, delete, import and apply; return what a caller needs."""
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work)
    copy = os.path.join(work, 'scene_copy.ma')
    shutil.copy2(source, copy)
    cmds.file(copy, open=True, force=True)
    folder = os.path.join(work, 'roll_layers')
    scene = MayaScene()
    before = snapshot()
    print('SNAPSHOT nodes', len(before['nodes']), 'driven plugs', len(before['plugs']))

    journals = []
    roots = {}
    for path in GROUPS:
        roots[registration.unique_root_key(path, roots)] = path
    resolver = Resolver(scene, roots)
    layers = []
    for key, path in roots.items():
        for tab, kinds in DEFAULT_KINDS.items():
            layer = capture_mod.capture_paths(
                scene, resolver, [path], kinds, registration.selection_layer_id(tab, key),
                tab, key, name_policy={'suffixes': {}}, profile={},
                include_descendants=True)
            if layer.note:
                print('CAPTURE_NOTE', layer.id, layer.note[:400])
            if not layer.rows:
                continue
            layer.tab = tab_for_kinds(layer.kinds())
            layers.append(layer)
    print('REGISTERED', [(l.id, l.tab, len(l.rows), l.kinds()) for l in layers])

    for layer in layers:
        export = Layer(id=layer.id, tab=layer.tab, scope=layer.scope,
                       requires=layer.requires, name_policy=layer.name_policy,
                       rows=layer.rows, note=layer.note)
        export.roots = {k: roots[k] for k in referenced_root_keys(export) if roots.get(k)}
        store.write_layer(folder, export)
        store.update_manifest(folder, export, roots)
    print('EXPORTED', len(store.list_layer_files(folder)), 'files')

    cmds.delete(GROUPS)

    imported, import_roots = [], {}
    for path in store.list_layer_files(folder):
        layer = store.read_layer(path)
        add, conflicts, unknown = registration.plan_import_roots(
            layer, dict(layer.roots) or store.roots_beside(path), import_roots)
        for key, root_path in add:
            import_roots[key] = root_path
        if conflicts or unknown:
            print('IMPORT_ROOTS', layer.id, conflicts, unknown)
        imported.append(layer)
    resolver = Resolver(scene, import_roots)

    for stage in (1, 2, 3, 4):
        stage_layers = [l for l in imported if l.tab == stage]
        if not stage_layers:
            print('STAGE', stage, 'no layers')
            continue
        row_ids = set()
        for layer in stage_layers:
            for row in layer.rows:
                row.pose = True
                row_ids.add(row.id)
        options = {'journal_dir': os.path.join(folder, '.rig_layers', 'journals'),
                   'on_error': 'skip', 'create_boundary': True, 'create_parents': True}
        started = time.time()
        report_ = apply_mod.apply_rows(scene, stage_layers, resolver, row_ids, options)
        journals.append(report_.journal_path)
        reasons = collections.Counter(item['status'] + ' | ' + item['reason'][:140]
                                      for item in report_.skipped)
        print('STAGE', stage, 'applied', len(report_.applied), 'skipped',
              len(report_.skipped), 'seconds', round(time.time() - started, 1))
        for reason, count in reasons.most_common(20):
            print('   SKIP', count, reason)
        for note in report_.notes[:10]:
            print('   NOTE', note[:200])

    after = snapshot()
    report(label, before, after)
    report_details(before, after)
    return {'before': before, 'after': after, 'journals': journals,
            'folder': folder, 'scene': scene}


def main():
    source, work = sys.argv[1], sys.argv[2]
    roundtrip(source, work)


if __name__ == '__main__':
    main()
