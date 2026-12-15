"""Offline checks for the dependency closure.

Staged capture (tab depth 1-4) used to lose everything that depends on nodes a
stage does not capture itself: plain connections, driven keys, and the utility
nodes that live outside every root but are destroyed with the groups.

No Maya and no PySide6: the scene is the in-memory FakeScene.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from rig_layers.core import apply as apply_mod
from rig_layers.core import capture as capture_mod
from rig_layers.core import journal as journal_mod
from rig_layers.core import store
from rig_layers.core.identity import Resolver
from rig_layers.core.schema import (BLOCKED, MISSING, OK, UNSUPPORTED, Layer, Ref,
                                    Row, tab_for_kinds)
from rig_layers.core.testing import FakeScene

RIG = 'rig_root'
SKELETON = RIG + '|skeleton_grp'
SYSTEM = RIG + '|system_grp'
CONTROLS = RIG + '|controls_grp'
ROOTS = {'SKELETON_GRP': SKELETON, 'SYSTEM_GRP': SYSTEM, 'CONTROLS_GRP': CONTROLS}
# One layer per tab, the way Register selection builds them now. The tabs are
# not cumulative any more, and mesh and skin are not captured at all.
STAGE_KINDS = {1: ('joint', 'transform'),
               2: ('controller',),
               3: ('locator',),
               4: ('ik_handle',),
               5: ('constraint',),
               6: ('driven_key',)}
# The auxiliary layers of one root, listed on the last tab.
AUX_KINDS = (('connections', ('connection',)),
              ('utility', ('utility',)))
AUX_TAB = 6
CURVE = {'type': 'nurbsCurve', 'name': 'switchShape', 'degree': 1,
         'points': [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]], 'knots': [0.0, 1.0],
         'periodic': False, 'closed': False, 'display': {}}


def build_scene() -> FakeScene:
    """A rig shaped like the real one: switch, reverse node, spline IK, skin."""
    scene = FakeScene()
    scene.add(RIG, 'transform')
    for path in (SKELETON, SYSTEM, CONTROLS):
        scene.add(path, 'transform', RIG)
    scene.add(SKELETON + '|root_jnt', 'joint', SKELETON)
    scene.add(SKELETON + '|root_jnt|mid_jnt', 'joint', SKELETON + '|root_jnt')
    scene.add(CONTROLS + '|fk_grp', 'transform', CONTROLS)
    scene.add(CONTROLS + '|fk_grp|fk_jnt', 'joint', CONTROLS + '|fk_grp')
    scene.add(CONTROLS + '|switch_ctl', 'transform', CONTROLS, shapes=[dict(CURVE)],
              user_attrs=[{'name': 'IK_FK_Switch', 'type': 'double', 'value': 1.0}])
    # A reverse node outside every root: destroyed with the groups, never recreated.
    scene.add('switch_REV', 'reverse', None,
              attrs={'inputX': 0.0, 'outputX': 0.0},
              types={'inputX': 'double', 'outputX': 'double'})
    scene.connect(CONTROLS + '|switch_ctl.IK_FK_Switch', 'switch_REV.inputX')
    scene.connect('switch_REV.outputX', CONTROLS + '|fk_grp.visibility')
    # A plain inside-to-inside connection on a stage that captures no node rows.
    scene.connect(CONTROLS + '|switch_ctl.IK_FK_Switch', CONTROLS + '|fk_grp.translateX')
    # A driven key whose driver passes through a unit conversion node.
    scene.add('heelUnit', 'unitConversion', None,
              attrs={'input': 0.0, 'output': 0.0},
              types={'input': 'double', 'output': 'double'})
    scene.connect(CONTROLS + '|switch_ctl.rotateX', 'heelUnit.input')
    scene.add(SKELETON + '|root_jnt_animCurve', 'animCurveUA', None,
              extra={'driver': 'heelUnit.output', 'driven': SKELETON + '|root_jnt.rotateX',
                     'keys': [{'driver_value': 0.0, 'value': 0.0},
                              {'driver_value': 45.0, 'value': 45.0}]})
    scene.connect('heelUnit.output', SKELETON + '|root_jnt_animCurve.input')
    scene.connect(SKELETON + '|root_jnt_animCurve.output', SKELETON + '|root_jnt.rotateX')
    # A spline IK handle that lives outside every root.
    scene.add(SYSTEM + '|spline_crv', 'transform', SYSTEM,
              shapes=[dict(CURVE, name='splineShape')])
    scene.add(SYSTEM + '|spline_crv|splineShape', 'nurbsCurve', SYSTEM + '|spline_crv')
    scene.add('spline_ik_handle', 'ikHandle', None,
              extra={'solver': 'ikSplineSolver', 'start': SKELETON + '|root_jnt',
                     'end': SKELETON + '|root_jnt|mid_jnt', 'attrs': {},
                     'curve': SYSTEM + '|spline_crv|splineShape'})
    # A skin cluster on a captured shape, outside every root.
    scene.add('spline_skinCluster', 'skinCluster', None,
              extra={'geometry': SYSTEM + '|spline_crv|splineShape',
                     'influences': [CONTROLS + '|fk_grp|fk_jnt', SKELETON + '|root_jnt'],
                     'weights': [[1.0, 0.0], [0.5, 0.5]]})
    # An orphan constraint with no targets at all.
    scene.add(CONTROLS + '|fk_grp|orphan_pointConstraint1', 'pointConstraint',
              CONTROLS + '|fk_grp',
              extra={'targets': [], 'aliases': [], 'indices': [], 'axes': {},
                     'settings': {}, 'destination': CONTROLS + '|fk_grp'})
    # A pole vector constraint, which refuses maintainOffset.
    scene.add(CONTROLS + '|fk_grp|fk_jnt|pv', 'poleVectorConstraint',
              CONTROLS + '|fk_grp|fk_jnt',
              extra={'targets': [CONTROLS + '|switch_ctl'], 'aliases': ['switch_ctl_w0'],
                     'indices': [0], 'axes': {}, 'settings': {},
                     'destination': CONTROLS + '|fk_grp|fk_jnt'})
    scene.nodes[CONTROLS + '|fk_grp|fk_jnt|pv']['attrs']['switch_ctl_w0'] = 1.0
    scene.nodes[CONTROLS + '|fk_grp|fk_jnt|pv']['types']['switch_ctl_w0'] = 'double'
    return scene


def empty_scene() -> FakeScene:
    scene = FakeScene()
    scene.add(RIG, 'transform')
    return scene


def register(scene: FakeScene, roots=None):
    """What Register selection does, stage by stage, at core level."""
    roots = dict(roots or ROOTS)
    resolver = Resolver(scene, roots)
    layers = []
    for key, path in roots.items():
        for tab, kinds in STAGE_KINDS.items():
            layer = capture_mod.capture_paths(
                scene, resolver, [path], kinds, 'S{}_{}'.format(tab, key), tab, key,
                name_policy={'suffixes': {}}, profile={}, include_descendants=True)
            if not layer.rows:
                continue
            layer.tab = tab_for_kinds(layer.kinds())
            layers.append(layer)
        for suffix, kinds in AUX_KINDS:
            layer = capture_mod.capture_paths(
                scene, resolver, [path], kinds,
                'S{}_{}_{}'.format(AUX_TAB, key, suffix), AUX_TAB, key,
                name_policy={'suffixes': {}}, profile={}, include_descendants=True)
            if not layer.rows:
                continue
            layer.tab = tab_for_kinds(layer.kinds())
            layers.append(layer)
    return layers, resolver


def apply_stages(scene, layers, resolver, folder=None):
    """Apply the layers stage by stage, the way the dialog does.

    ``folder`` keeps the journals alive so a caller can revert them; without
    it every stage gets its own throwaway directory.
    """
    reports = []
    for stage in (1, 2, 3, 4, 5, 6):
        stage_layers = [layer for layer in layers if layer.tab == stage]
        if not stage_layers:
            continue
        row_ids = set()
        for layer in stage_layers:
            for row in layer.rows:
                row.pose = True
                row_ids.add(row.id)
        options = {'on_error': 'skip', 'create_boundary': True,
                   'create_parents': True}
        if folder is None:
            with tempfile.TemporaryDirectory() as temporary:
                reports.append(apply_mod.apply_rows(
                    scene, stage_layers, resolver, row_ids,
                    dict(options, journal_dir=temporary)))
        else:
            reports.append(apply_mod.apply_rows(
                scene, stage_layers, resolver, row_ids,
                dict(options, journal_dir=folder)))
    return reports


class StageCaptureTests(unittest.TestCase):
    """A stage must see the nodes under its roots even when it captures none."""

    def test_the_connections_layer_captures_connections_without_node_kinds(self):
        layers, _ = register(build_scene())
        rows = [row for layer in layers for row in layer.rows if row.kind == 'connection']
        self.assertTrue(rows)
        inside = [row for row in rows if row.kind == 'connection'
                  and row.structure['destination']['ref'].get('root')]
        self.assertTrue(inside, 'an inside-to-inside connection must be captured')

    def test_the_driven_key_layer_captures_driven_keys_without_node_kinds(self):
        layers, _ = register(build_scene())
        driven = [layer for layer in layers if layer.tab == 6]
        rows = [row for layer in driven for row in layer.rows]
        self.assertIn('driven_key', {row.kind for row in rows})

    def test_stage_tab_is_not_downgraded_by_the_dialog_rule(self):
        layers, _ = register(build_scene())
        for layer in layers:
            self.assertIn(layer.tab, (1, 2, 3, 4, 5, 6))
            self.assertEqual(layer.tab, tab_for_kinds(layer.kinds()))


class UtilityClosureTests(unittest.TestCase):
    def test_reverse_node_outside_every_root_is_captured(self):
        layers, _ = register(build_scene())
        rows = [row for layer in layers for row in layer.rows if row.kind == 'utility']
        self.assertEqual([row.structure['path'] for row in rows], ['switch_REV'])
        self.assertEqual(rows[0].structure['type'], 'reverse')

    def test_unit_conversion_is_not_captured_as_a_utility(self):
        layers, _ = register(build_scene())
        paths = [row.structure['path'] for layer in layers for row in layer.rows
                 if row.kind == 'utility']
        self.assertNotIn('heelUnit', paths)

    def test_utility_connections_are_captured_both_ways(self):
        layers, _ = register(build_scene())
        rows = [row for layer in layers for row in layer.rows if row.kind == 'connection']
        pairs = {(row.structure['source']['attr'], row.structure['destination']['attr'])
                 for row in rows}
        self.assertIn(('IK_FK_Switch', 'inputX'), pairs)
        self.assertIn(('outputX', 'visibility'), pairs)

    def test_driven_key_driver_walks_through_the_unit_conversion(self):
        layers, _ = register(build_scene())
        rows = [row for layer in layers for row in layer.rows if row.kind == 'driven_key']
        self.assertEqual(len(rows), 1)
        driver = rows[0].structure['driver']['ref']
        self.assertNotIn('path', driver, 'the driver must be the real source, not the '
                                        'unit conversion node')
        self.assertEqual(driver.get('root'), 'CONTROLS_GRP')


class RoundTripTests(unittest.TestCase):
    def apply_stages(self, scene, layers, resolver):
        return apply_stages(scene, layers, resolver)

    def test_groups_come_back_with_their_dependencies(self):
        scene = build_scene()
        layers, _ = register(scene)
        for group in (SKELETON, SYSTEM, CONTROLS):
            scene.delete([group])
        # Maya deletes the dependency nodes that only exist to serve the groups.
        for orphan in ('switch_REV', 'heelUnit', SKELETON + '|root_jnt_animCurve',
                       'spline_ik_handle', 'spline_skinCluster'):
            scene.delete([orphan])
        self.assertFalse(scene.exists(CONTROLS))
        self.assertFalse(scene.exists('switch_REV'))

        target = empty_scene()
        resolver = Resolver(target, ROOTS)
        reports = self.apply_stages(target, layers, resolver)
        skipped = [item for report in reports for item in report.skipped]
        self.assertEqual(skipped, [], 'no row may be skipped: {}'.format(skipped[:5]))

        for group in (SKELETON, SYSTEM, CONTROLS):
            self.assertTrue(target.exists(group), group)
        self.assertTrue(target.exists('switch_REV'))
        self.assertEqual(target.node_type('switch_REV'), 'reverse')
        self.assertIn([CONTROLS + '|switch_ctl.IK_FK_Switch', 'switch_REV.inputX'],
                      target.links)
        self.assertIn(['switch_REV.outputX', CONTROLS + '|fk_grp.visibility'],
                      target.links)
        self.assertIn([CONTROLS + '|switch_ctl.IK_FK_Switch',
                       CONTROLS + '|fk_grp.translateX'], target.links)
        self.assertTrue(target.exists('spline_ik_handle'))
        # Skin clusters are not captured any more, so nothing rebuilds them.
        self.assertFalse(target.exists('spline_skinCluster'))
        self.assertTrue(target.exists(CONTROLS + '|fk_grp|orphan_pointConstraint1'))
        self.assertTrue(target.exists(CONTROLS + '|fk_grp|fk_jnt|pv'))

    def test_utility_row_is_applied_before_the_connection_that_uses_it(self):
        scene = build_scene()
        layers, _ = register(scene)
        for group in (SKELETON, SYSTEM, CONTROLS):
            scene.delete([group])
        for orphan in ('switch_REV', 'heelUnit', SKELETON + '|root_jnt_animCurve',
                       'spline_ik_handle', 'spline_skinCluster'):
            scene.delete([orphan])
        target = empty_scene()
        resolver = Resolver(target, ROOTS)
        reports = self.apply_stages(target, layers, resolver)
        self.assertEqual([item for report in reports for item in report.skipped], [])
        self.assertIn([CONTROLS + '|switch_ctl.IK_FK_Switch', 'switch_REV.inputX'],
                      target.links)


class ConstraintTests(unittest.TestCase):
    def test_constraint_without_targets_is_captured_and_reported(self):
        layers, _ = register(build_scene())
        rows = [row for layer in layers for row in layer.rows if row.kind == 'constraint'
                and row.structure.get('type') == 'pointConstraint']
        self.assertTrue(rows)
        self.assertEqual(rows[0].structure['targets'], [])

    def test_pole_vector_constraint_apply_passes_no_maintain_offset(self):
        scene = build_scene()
        layers, _ = register(scene)
        for group in (SKELETON, SYSTEM, CONTROLS):
            scene.delete([group])
        target = empty_scene()
        resolver = Resolver(target, ROOTS)
        constraints = [layer for layer in layers if layer.tab == 5]
        row_ids = {row.id for layer in constraints for row in layer.rows}
        with tempfile.TemporaryDirectory() as folder:
            report = apply_mod.apply_rows(
                target, constraints, resolver, row_ids,
                {'journal_dir': folder, 'on_error': 'skip', 'create_boundary': True,
                 'create_parents': True})
        self.assertEqual([item for item in report.skipped
                          if 'maintainOffset' in item['reason']], [])


class WeightSourceFallbackTests(unittest.TestCase):
    """A layer from an older build has no utility row for a weight source.

    Blocking the whole constraint used to throw away the joints it positions,
    so the stored weight is applied instead and the row is reported as a note.
    """

    NODE = SKELETON + '|root_jnt|mid_jnt|mid_jnt_parentConstraint1'

    def build(self):
        scene = FakeScene()
        scene.add(RIG, 'transform')
        for path in (SKELETON, SYSTEM, CONTROLS):
            scene.add(path, 'transform', RIG)
        scene.add(SKELETON + '|root_jnt', 'joint', SKELETON)
        scene.add(SKELETON + '|root_jnt|mid_jnt', 'joint', SKELETON + '|root_jnt')
        scene.add(CONTROLS + '|switch_ctl', 'transform', CONTROLS,
                  user_attrs=[{'name': 'IK_FK_Switch', 'type': 'double', 'value': 1.0}])
        scene.add('switch_REV', 'reverse', None,
                  attrs={'inputX': 0.0, 'outputX': 0.0},
                  types={'inputX': 'double', 'outputX': 'double'})
        scene.connect(CONTROLS + '|switch_ctl.IK_FK_Switch', 'switch_REV.inputX')
        scene.add(self.NODE, 'parentConstraint', SKELETON + '|root_jnt|mid_jnt',
                  extra={'targets': [CONTROLS + '|switch_ctl'],
                         'aliases': ['switch_ctl_w0'], 'indices': [0],
                         'axes': {'translate': list('xyz'), 'rotate': list('xyz')},
                         'settings': {},
                         'destination': SKELETON + '|root_jnt|mid_jnt'})
        scene.nodes[self.NODE]['attrs']['switch_ctl_w0'] = 0.75
        scene.nodes[self.NODE]['types']['switch_ctl_w0'] = 'double'
        scene.connect('switch_REV.outputX', self.NODE + '.switch_ctl_w0')
        return scene

    def old_export(self, scene):
        """Layers as an older build wrote them: no utility row, no connection rows."""
        layers, _ = register(scene)
        for layer in layers:
            layer.rows = [row for row in layer.rows
                          if row.kind not in ('utility', 'connection')]
        return layers

    def test_capture_keeps_the_weight_next_to_its_source(self):
        scene = self.build()
        layers, _ = register(scene)
        rows = [row for layer in layers for row in layer.rows if row.kind == 'constraint']
        self.assertTrue(rows)
        target = rows[0].structure['targets'][0]
        self.assertIn('weight_source', target)
        self.assertEqual(target['weight'], 0.75)

    def test_missing_weight_source_falls_back_to_the_stored_weight(self):
        scene = self.build()
        layers = self.old_export(scene)
        for group in (SKELETON, SYSTEM, CONTROLS):
            scene.delete([group])
        scene.delete(['switch_REV'])
        target = empty_scene()
        resolver = Resolver(target, ROOTS)
        reports = apply_stages(target, layers, resolver)
        skipped = [item for report in reports for item in report.skipped]
        self.assertEqual(skipped, [], 'nothing may be lost: {}'.format(skipped[:3]))
        self.assertTrue(target.exists(self.NODE))
        self.assertEqual(target.get_attr(self.NODE + '.switch_ctl_w0'), 0.75)
        notes = [note for report in reports for note in report.notes]
        self.assertTrue(any('weight source' in note for note in notes), notes)

    def test_missing_weight_source_without_a_stored_weight_still_blocks(self):
        scene = self.build()
        layers = self.old_export(scene)
        for layer in layers:
            for row in layer.rows:
                for item in row.structure.get('targets') or []:
                    item.pop('weight', None)
        for group in (SKELETON, SYSTEM, CONTROLS):
            scene.delete([group])
        scene.delete(['switch_REV'])
        target = empty_scene()
        resolver = Resolver(target, ROOTS)
        reports = apply_stages(target, layers, resolver)
        skipped = [item for report in reports for item in report.skipped]
        self.assertTrue(any('weight source' in item['reason'] for item in skipped),
                        skipped)


class IkHandleTests(unittest.TestCase):
    def test_handle_outside_every_root_is_captured_with_its_curve(self):
        layers, _ = register(build_scene())
        rows = [row for layer in layers for row in layer.rows if row.kind == 'ik_handle']
        self.assertEqual(len(rows), 1)
        structure = rows[0].structure
        self.assertEqual(structure['path'], 'spline_ik_handle')
        self.assertTrue(structure.get('curve'))

    def test_pole_vector_constraint_under_a_handle_is_not_captured_twice(self):
        scene = build_scene()
        scene.add(SYSTEM + '|handle', 'ikHandle', SYSTEM,
                  extra={'solver': 'ikRPsolver', 'start': SKELETON + '|root_jnt',
                         'end': SKELETON + '|root_jnt|mid_jnt', 'attrs': {}, 'curve': ''})
        scene.add(SYSTEM + '|handle|handle_pv', 'poleVectorConstraint', SYSTEM + '|handle',
                  extra={'targets': [CONTROLS + '|switch_ctl'],
                         'aliases': ['switch_ctl_w0'], 'indices': [0], 'axes': {},
                         'settings': {}, 'destination': SYSTEM + '|handle'})
        layers, _ = register(scene)
        rows = [row for layer in layers for row in layer.rows
                if row.kind == 'constraint'
                and row.structure.get('type') == 'poleVectorConstraint']
        self.assertEqual([row.structure['name'] for row in rows], ['pv'])


class SkinTests(unittest.TestCase):
    def test_skin_clusters_are_not_captured_any_more(self):
        # Skin and mesh are out of the layer set: Register selection never asks
        # for them, so no row describes a skin cluster.
        layers, _ = register(build_scene())
        rows = [row for layer in layers for row in layer.rows
                if row.kind in ('skin', 'mesh')]
        self.assertEqual(rows, [])


class ConstraintDestinationTests(unittest.TestCase):
    """A constraint node is not always parented under the node it drives.

    The real rig keeps some constraint nodes under a sibling of the node they
    constrain, so the destination has to come from the constraint outputs. When
    the destination is read from the parent instead, the import drives the wrong
    node and the real destination is left unconnected.
    """

    def misparented_scene(self) -> FakeScene:
        scene = FakeScene()
        scene.add(RIG, 'transform')
        for path in (SKELETON, SYSTEM, CONTROLS):
            scene.add(path, 'transform', RIG)
        for name in ('sibling', 'target', 'driver'):
            scene.add(CONTROLS + '|' + name, 'transform', CONTROLS)
        node = CONTROLS + '|sibling|target_pointConstraint1'
        scene.add(node, 'pointConstraint', CONTROLS + '|sibling',
                  extra={'targets': [CONTROLS + '|driver'], 'aliases': ['driver_w0'],
                         'indices': [0], 'axes': {'translate': ['x', 'y', 'z']},
                         'settings': {}, 'destination': CONTROLS + '|target'})
        scene.nodes[node]['attrs']['driver_w0'] = 1.0
        scene.nodes[node]['types']['driver_w0'] = 'double'
        return scene

    def test_destination_is_not_taken_from_the_parent(self):
        layers, _ = register(self.misparented_scene())
        rows = [row for layer in layers for row in layer.rows if row.kind == 'constraint']
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0].structure.get('parent'),
                        'the parent of the constraint node must be stored')
        self.assertNotEqual(rows[0].structure['destination'], rows[0].structure['parent'])

    def test_import_drives_the_destination_and_keeps_the_parent(self):
        scene = self.misparented_scene()
        layers, _ = register(scene)
        for group in (SKELETON, SYSTEM, CONTROLS):
            scene.delete([group])
        target = empty_scene()
        resolver = Resolver(target, ROOTS)
        reports = apply_stages(target, layers, resolver)
        self.assertEqual([item for report in reports for item in report.skipped], [])
        created = [path for path, data in target.nodes.items()
                   if data['type'] == 'pointConstraint']
        self.assertEqual(len(created), 1)
        self.assertEqual(target.nodes[created[0]]['extra']['destination'],
                         CONTROLS + '|target')
        self.assertEqual(target.parent(created[0]), CONTROLS + '|sibling')


class DrivenKeyTests(unittest.TestCase):
    """A driven key has to come back with its own keys and curve type."""

    def test_capture_keeps_curve_type_and_keys(self):
        layers, _ = register(build_scene())
        rows = [row for layer in layers for row in layer.rows if row.kind == 'driven_key']
        self.assertEqual(len(rows), 1)
        structure = rows[0].structure
        self.assertEqual(structure['curve_type'], 'animCurveUA')
        self.assertEqual([key['driver_value'] for key in structure['keys']], [0.0, 45.0])
        self.assertEqual([key['value'] for key in structure['keys']], [0.0, 45.0])

    def test_import_rebuilds_the_curve_with_the_same_keys(self):
        scene = build_scene()
        layers, _ = register(scene)
        for group in (SKELETON, SYSTEM, CONTROLS):
            scene.delete([group])
        for orphan in ('switch_REV', 'heelUnit', SKELETON + '|root_jnt_animCurve',
                       'spline_ik_handle', 'spline_skinCluster'):
            scene.delete([orphan])
        target = empty_scene()
        resolver = Resolver(target, ROOTS)
        reports = apply_stages(target, layers, resolver)
        self.assertEqual([item for report in reports for item in report.skipped], [])
        curve = target.anim_curve(SKELETON + '|root_jnt.rotateX')
        self.assertIsNotNone(curve)
        self.assertEqual(curve['type'], 'animCurveUA')
        self.assertEqual([key['driver_value'] for key in curve['keys']], [0.0, 45.0])
        self.assertEqual([key['value'] for key in curve['keys']], [0.0, 45.0])


class EffectorNameTests(unittest.TestCase):
    """Maya names an end effector by creation order.

    Two handles can therefore want each other's name, so the stored name is
    applied after the whole run in two passes instead of per handle.
    """

    def handle_scene(self) -> FakeScene:
        scene = FakeScene()
        scene.add(RIG, 'transform')
        for path in (SKELETON, SYSTEM, CONTROLS):
            scene.add(path, 'transform', RIG)
        scene.add(SKELETON + '|a_jnt', 'joint', SKELETON)
        scene.add(SKELETON + '|a_jnt|b_jnt', 'joint', SKELETON + '|a_jnt')
        scene.add(SYSTEM + '|handle', 'ikHandle', SYSTEM,
                  extra={'solver': 'ikRPsolver', 'start': SKELETON + '|a_jnt',
                         'end': SKELETON + '|a_jnt|b_jnt', 'attrs': {}, 'curve': '',
                         'effector': 'effector7'})
        return scene

    def test_capture_stores_the_effector_name(self):
        layers, _ = register(self.handle_scene())
        rows = [row for layer in layers for row in layer.rows if row.kind == 'ik_handle']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].structure['effector'], 'effector7')

    def test_two_pass_rename_never_hands_out_a_suffix(self):
        scene = FakeScene()
        scene.add('|jnt', 'joint')
        scene.add('|jnt|effector1', 'ikEffector', '|jnt', extra={'marker': 'A'})
        scene.add('|jnt|effector2', 'ikEffector', '|jnt', extra={'marker': 'B'})
        scene.queue_effector_rename('|jnt|effector1', 'effector2')
        scene.queue_effector_rename('|jnt|effector2', 'effector1')
        scene.flush_effector_renames()
        self.assertEqual(sorted(scene.children('|jnt', type='ikEffector')),
                         ['|jnt|effector1', '|jnt|effector2'])
        self.assertEqual(scene.nodes['|jnt|effector2']['extra']['marker'], 'A')
        self.assertEqual(scene.nodes['|jnt|effector1']['extra']['marker'], 'B')


class RevertTests(unittest.TestCase):
    """The journal has to undo the whole import, reparent and rename included."""

    def test_revert_undoes_every_stage(self):
        scene = build_scene()
        layers, _ = register(scene)
        for group in (SKELETON, SYSTEM, CONTROLS):
            scene.delete([group])
        for orphan in ('switch_REV', 'heelUnit', SKELETON + '|root_jnt_animCurve',
                       'spline_ik_handle', 'spline_skinCluster'):
            scene.delete([orphan])
        target = empty_scene()
        resolver = Resolver(target, ROOTS)
        with tempfile.TemporaryDirectory() as folder:
            reports = apply_stages(target, layers, resolver, folder)
            self.assertEqual([item for report in reports for item in report.skipped], [])
            for report in reversed(reports):
                result = journal_mod.revert(target, report.journal_path)
                self.assertEqual(result['failed'], [], result['failed'])
                self.assertEqual(result['problems'], [], result['problems'])
        for group in (SKELETON, SYSTEM, CONTROLS):
            self.assertFalse(target.exists(group), group)
        self.assertFalse(target.exists('switch_REV'))
        self.assertFalse(target.exists('spline_ik_handle'))
        self.assertFalse(target.exists('spline_skinCluster'))
        self.assertEqual([path for path, data in target.nodes.items()
                          if data['type'] in ('pointConstraint', 'poleVectorConstraint',
                                              'animCurveUA', 'ikEffector')], [])

    def test_revert_restores_a_reparented_constraint(self):
        scene = FakeScene()
        scene.add(RIG, 'transform')
        for path in (SKELETON, SYSTEM, CONTROLS):
            scene.add(path, 'transform', RIG)
        for name in ('sibling', 'target', 'driver'):
            scene.add(CONTROLS + '|' + name, 'transform', CONTROLS)
        node = CONTROLS + '|sibling|target_pointConstraint1'
        scene.add(node, 'pointConstraint', CONTROLS + '|sibling',
                  extra={'targets': [CONTROLS + '|driver'], 'aliases': ['driver_w0'],
                         'indices': [0], 'axes': {'translate': ['x', 'y', 'z']},
                         'settings': {}, 'destination': CONTROLS + '|target'})
        scene.nodes[node]['attrs']['driver_w0'] = 1.0
        scene.nodes[node]['types']['driver_w0'] = 'double'
        layers, _ = register(scene)
        for group in (SKELETON, SYSTEM, CONTROLS):
            scene.delete([group])
        target = empty_scene()
        resolver = Resolver(target, ROOTS)
        with tempfile.TemporaryDirectory() as folder:
            reports = apply_stages(target, layers, resolver, folder)
            self.assertEqual([item for report in reports for item in report.skipped], [])
            for report in reversed(reports):
                result = journal_mod.revert(target, report.journal_path)
                self.assertEqual(result['failed'], [], result['failed'])
                self.assertEqual(result['problems'], [], result['problems'])
        self.assertEqual([path for path, data in target.nodes.items()
                          if data['type'] == 'pointConstraint'], [])


class ImportedPoseTests(unittest.TestCase):
    """A row read back from a layer file must restore the values it stored.

    Pose is transient, so it is never written, and the dialog never turns it
    on. A row that came back with the flag off made every Apply create the
    nodes without their transforms, so the rig collapsed at the origin.
    """

    def test_imported_rows_apply_their_values(self):
        scene = build_scene()
        scene.set_attr(SKELETON + '|root_jnt.translate', [12.5, 0.0, 0.0])
        layers, _ = register(scene)
        with tempfile.TemporaryDirectory() as folder:
            for layer in layers:
                store.write_layer(folder, layer)
            imported = [store.read_layer(path) for path in store.list_layer_files(folder)]
        for layer in imported:
            for row in layer.rows:
                self.assertTrue(row.pose, 'imported row must restore its values: ' + row.id)
        for group in (SKELETON, SYSTEM, CONTROLS):
            scene.delete([group])
        for orphan in ('switch_REV', 'heelUnit', SKELETON + '|root_jnt_animCurve',
                       'spline_ik_handle', 'spline_skinCluster'):
            scene.delete([orphan])
        target = empty_scene()
        resolver = Resolver(target, ROOTS)
        row_ids = {row.id for layer in imported for row in layer.rows}
        with tempfile.TemporaryDirectory() as journal_dir:
            apply_mod.apply_rows(target, imported, resolver, row_ids,
                                 {'journal_dir': journal_dir, 'on_error': 'skip',
                                  'create_boundary': True, 'create_parents': True})
        self.assertEqual(target.get_attr(SKELETON + '|root_jnt.translate'), [12.5, 0.0, 0.0])


class ReapplyTests(unittest.TestCase):
    """Applying the same layers to a scene that already holds them must not grow it.

    A row that builds a node has to notice the node it built last time. An
    orphan constraint drives no plug, so nothing but its stored name can tell a
    second apply from the first one, and a handle row rebuilds the handle and
    leaves Maya to name a second end effector.
    """

    def handle_scene(self) -> FakeScene:
        scene = FakeScene()
        scene.add(RIG, 'transform')
        for path in (SKELETON, SYSTEM, CONTROLS):
            scene.add(path, 'transform', RIG)
        scene.add(SKELETON + '|a_jnt', 'joint', SKELETON)
        scene.add(SKELETON + '|a_jnt|b_jnt', 'joint', SKELETON + '|a_jnt')
        scene.add(SYSTEM + '|handle', 'ikHandle', SYSTEM,
                  extra={'solver': 'ikRPsolver', 'start': SKELETON + '|a_jnt',
                         'end': SKELETON + '|a_jnt|b_jnt', 'attrs': {}, 'curve': '',
                         'effector': 'effector7'})
        return scene

    def cleared(self, scene: FakeScene):
        layers, _ = register(scene)
        for group in (SKELETON, SYSTEM, CONTROLS):
            scene.delete([group])
        for orphan in ('switch_REV', 'heelUnit', SKELETON + '|root_jnt_animCurve',
                       'spline_ik_handle', 'spline_skinCluster'):
            scene.delete([orphan])
        return layers

    def test_orphan_constraint_is_not_created_a_second_time(self):
        layers = self.cleared(build_scene())
        target = empty_scene()
        resolver = Resolver(target, ROOTS)
        apply_stages(target, layers, resolver)
        before = sorted(path for path, data in target.nodes.items()
                        if data['type'].endswith('Constraint'))
        target.log.clear()
        apply_stages(target, layers, resolver)
        self.assertEqual([line for line in target.log
                          if line.startswith('create ') and 'Constraint' in line], [])
        self.assertEqual(sorted(path for path, data in target.nodes.items()
                                if data['type'].endswith('Constraint')), before)

    def test_handle_is_not_built_a_second_time(self):
        layers = self.cleared(self.handle_scene())
        target = empty_scene()
        resolver = Resolver(target, ROOTS)
        apply_stages(target, layers, resolver)
        before = sorted(path for path, data in target.nodes.items()
                        if data['type'] in ('ikHandle', 'ikEffector'))
        target.log.clear()
        apply_stages(target, layers, resolver)
        self.assertEqual([line for line in target.log
                          if line.startswith('create ')
                          and ('ikHandle' in line or 'ikEffector' in line)], [])
        self.assertEqual(sorted(path for path, data in target.nodes.items()
                                if data['type'] in ('ikHandle', 'ikEffector')), before)


class PlanTests(unittest.TestCase):
    """A plan names the order, and what a run on its own will be missing.

    A tab apply runs one tab's layers alone, so the plan has to say which rows
    point at nodes another tab creates. Without that the run looks broken when
    it is only incomplete.
    """

    def _layers(self):
        joint = Row(id='joint:skeleton:base_jnt', kind='joint',
                    ref=Ref(root='skeleton', name='base_jnt', type='joint',
                            rel='base_jnt'))
        control = Row(id='controller:system:ctl', kind='controller',
                      ref=Ref(root='system', name='ctl', type='transform', rel='ctl'),
                      structure={'parent_ref': Ref(root='skeleton', name='base_jnt',
                                                   type='joint', rel='base_jnt').to_dict()})
        first = Layer(id='L01', tab=1, scope='skeleton', rows=[joint])
        second = Layer(id='L02', tab=2, scope='system', rows=[control])
        return first, second

    def test_plan_of_one_tab_reports_the_rows_that_point_outside(self):
        first, second = self._layers()
        steps = apply_mod.plan_steps([first, second], [second])
        self.assertEqual([step['id'] for step in steps], ['L02'])
        self.assertEqual(steps[0]['after'], ['L01'])
        self.assertEqual(steps[0]['waiting_for'], ['L01'])
        self.assertEqual(steps[0]['outside_rows'], {'L01': 1})

    def test_plan_of_every_layer_has_nothing_outside(self):
        first, second = self._layers()
        steps = apply_mod.plan_steps([first, second])
        self.assertEqual([step['id'] for step in steps], ['L01', 'L02'])
        self.assertEqual(steps[1]['waiting_for'], [])
        self.assertEqual(steps[1]['outside_rows'], {})

    def test_plan_marks_the_steps_an_earlier_run_applied(self):
        first, second = self._layers()
        steps = apply_mod.plan_steps([first, second], None, ['L01'])
        self.assertEqual([step['done'] for step in steps], [True, False])

    def test_external_refs_counts_a_row_once_per_layer(self):
        base = Row(id='joint:skeleton:base_jnt', kind='joint',
                   ref=Ref(root='skeleton', name='base_jnt', type='joint',
                           rel='base_jnt'))
        upper = Row(id='joint:skeleton:upper_jnt', kind='joint',
                    ref=Ref(root='skeleton', name='upper_jnt', type='joint',
                            rel='upper_jnt'))
        control = Row(id='controller:system:ctl', kind='controller',
                      ref=Ref(root='system', name='ctl', type='transform', rel='ctl'),
                      structure={
                          'parent_ref': Ref(root='skeleton', name='base_jnt',
                                           type='joint', rel='base_jnt').to_dict(),
                          'extra': {'ref': Ref(root='skeleton', name='upper_jnt',
                                              type='joint', rel='upper_jnt').to_dict()}})
        first = Layer(id='L01', tab=1, scope='skeleton', rows=[base, upper])
        second = Layer(id='L02', tab=2, scope='system', rows=[control])
        self.assertEqual(apply_mod.external_refs([first, second], [second]),
                         {'L02': {'L01': 1}})

    def test_plan_names_a_reference_cycle(self):
        first, second = self._layers()
        # L01 gains a row that points back at the controller L02 creates, so the
        # two layers need each other and cannot be ordered.
        first.rows.append(Row(
            id='controller:system:back', kind='controller',
            ref=Ref(root='system', name='back', type='transform', rel='back'),
            structure={'parent_ref': Ref(root='system', name='ctl', type='transform',
                                         rel='ctl').to_dict()}))
        steps = apply_mod.plan_steps([first, second])
        by_id = {step['id']: step for step in steps}
        self.assertEqual(by_id['L02']['cycle'], ['L01'])
        self.assertEqual(by_id['L01']['cycle'], ['L02'])

    def test_external_refs_ignores_a_layer_inside_the_run(self):
        first, second = self._layers()
        self.assertEqual(apply_mod.external_refs([first, second], [first, second]),
                         {})


def main() -> int:
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    results_dir = os.path.join(ROOT, 'validation', 'results')
    os.makedirs(results_dir, exist_ok=True)
    summary = {'suite': 'rig_layers_dependencies', 'tests': result.testsRun,
               'failures': len(result.failures), 'errors': len(result.errors),
               'skipped': len(result.skipped),
               'failed_names': [str(case) for case, _ in result.failures + result.errors]}
    with open(os.path.join(results_dir, 'rig_layers_dependencies.json'), 'w',
              encoding='utf-8') as stream:
        json.dump(summary, stream, ensure_ascii=False, indent=2)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    raise SystemExit(main())
