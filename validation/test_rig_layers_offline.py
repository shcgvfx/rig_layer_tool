"""Offline checks for the rig layer core.

No Maya and no PySide6: the scene is the in-memory FakeScene, so capture,
apply, journal and revert are proven without touching a real scene.
Node names here are synthetic fixtures, not names from any production rig.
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
from rig_layers.core import diff, journal, store
from rig_layers.core.adapters import constraint_json_v1, three_group
from rig_layers.core.identity import Resolver
from rig_layers.core.kinds import Context
from rig_layers.core.schema import (AMBIGUOUS, BLOCKED, DEPENDENCY_MISSING, KINDS,
                                    MISSING, OK, UNSUPPORTED, Layer, Ref, Row, SchemaError,
                                    layer_from_dict, layer_to_dict, referenced_root_keys,
                                    STATE_ONLY_KINDS, tab_for_kinds,
                                    validate_layer)
from rig_layers.core.testing import FakeScene, maya_scene_stub
from rig_layers.ui import registration

RIG = 'rig_root'
SKELETON = RIG + '|skeleton_grp'
SYSTEM = RIG + '|system_grp'
ROOTS = {'skeleton': SKELETON, 'system': SYSTEM}
ALIASES = {'upper': ['upper_alt']}


def build_scene() -> FakeScene:
    scene = FakeScene()
    scene.add(RIG, 'transform')
    scene.add(SKELETON, 'transform', RIG)
    scene.add(SYSTEM, 'transform', RIG)
    scene.add(SKELETON + '|base_jnt', 'joint', SKELETON,
              attrs={'translate': [0.0, 1.0, 0.0], 'rotate': [0.0, 0.0, 0.0],
                     'scale': [1.0, 1.0, 1.0], 'jointOrient': [0.0, 0.0, 0.0],
                     'world': [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 1.0, 0, 1.0]},
              types={'translate': 'double3', 'rotate': 'double3',
                     'scale': 'double3', 'jointOrient': 'double3'})
    scene.add(SKELETON + '|base_jnt|upper_jnt', 'joint', SKELETON + '|base_jnt',
              attrs={'translate': [0.0, 2.0, 0.0], 'rotate': [0.0, 0.0, 0.0],
                     'scale': [1.0, 1.0, 1.0], 'jointOrient': [0.0, 0.0, 0.0],
                     'world': [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 3.0, 0, 1.0]},
              types={'translate': 'double3', 'rotate': 'double3',
                     'scale': 'double3', 'jointOrient': 'double3'})
    scene.add(SYSTEM + '|handle_grp', 'transform', SYSTEM)
    return scene


def empty_scene() -> FakeScene:
    scene = FakeScene()
    scene.add(RIG, 'transform')
    scene.add(SKELETON, 'transform', RIG)
    scene.add(SYSTEM, 'transform', RIG)
    return scene


def resolver_for(scene: FakeScene) -> Resolver:
    return Resolver(scene, ROOTS, ALIASES)


def capture_skeleton(scene: FakeScene, layer_id: str = 'L01') -> Layer:
    resolver = resolver_for(scene)
    return capture_mod.capture_layer(scene, resolver, ['skeleton'],
                                     ('joint', 'transform'), layer_id, 1, 'skeleton')


class SchemaTests(unittest.TestCase):
    def test_roundtrip_keeps_rows(self):
        layer = capture_skeleton(build_scene())
        data = layer_to_dict(layer)
        again = layer_from_dict(data)
        self.assertEqual([row.id for row in layer.rows], [row.id for row in again.rows])
        self.assertEqual(layer.tab, again.tab)
        self.assertEqual(again.rows[0].values, layer.rows[0].values)

    def test_duplicate_id_rejected(self):
        row = Row(id='joint:skeleton:a', kind='joint',
                  ref=Ref(root='skeleton', name='a', type='joint', rel='a'))
        layer = Layer(id='L', rows=[row, row])
        with self.assertRaises(SchemaError):
            validate_layer(layer)

    def test_unknown_parent_rejected(self):
        row = Row(id='joint:skeleton:a', kind='joint',
                  ref=Ref(root='skeleton', name='a', type='joint', rel='a'),
                  parent='joint:skeleton:missing')
        with self.assertRaises(SchemaError):
            validate_layer(Layer(id='L', rows=[row]))

    def test_connection_row_requires_plug_specs(self):
        row = Row(id='connection:x', kind='connection', structure={'source': {}})
        with self.assertRaises(SchemaError):
            validate_layer(Layer(id='L', rows=[row]))

    def test_unsupported_version_rejected(self):
        layer = capture_skeleton(build_scene())
        data = layer_to_dict(layer)
        data['version'] = 99
        with self.assertRaises(SchemaError):
            layer_from_dict(data)


class ResolverTests(unittest.TestCase):
    def test_exact_relative_path(self):
        resolver = resolver_for(build_scene())
        ref = Ref(root='skeleton', name='base_jnt', type='joint', rel='base_jnt')
        resolution = resolver.resolve(ref)
        self.assertEqual(resolution.status, OK)
        self.assertEqual(resolution.path, SKELETON + '|base_jnt')

    def test_unique_leaf_name(self):
        resolver = resolver_for(build_scene())
        ref = Ref(root='skeleton', name='upper_jnt', type='joint', rel='')
        self.assertEqual(resolver.resolve(ref).path, SKELETON + '|base_jnt|upper_jnt')

    def test_alias_resolves(self):
        scene = FakeScene()
        scene.add(RIG, 'transform')
        scene.add(SKELETON, 'transform', RIG)
        scene.add(SKELETON + '|upper_alt_jnt', 'joint', SKELETON)
        resolver = Resolver(scene, ROOTS, {'upper_jnt': ['upper_alt_jnt']})
        ref = Ref(root='skeleton', name='upper_jnt', type='joint', rel='')
        resolution = resolver.resolve(ref)
        self.assertEqual(resolution.status, OK)
        self.assertEqual(resolution.path, SKELETON + '|upper_alt_jnt')

    def test_ambiguous_is_reported_not_picked(self):
        scene = build_scene()
        scene.add(SYSTEM + '|base_jnt', 'joint', SYSTEM)
        resolver = resolver_for(scene)
        ref = Ref(root='skeleton', name='base_jnt', type='joint', rel='')
        self.assertEqual(resolver.resolve(ref).status, OK)
        ref = Ref(root='system', name='base_jnt', type='joint', rel='')
        self.assertEqual(resolver.resolve(ref).status, OK)
        both = Resolver(scene, {'both': RIG}, ALIASES)
        self.assertEqual(both.resolve(
            Ref(root='both', name='base_jnt', type='joint', rel='')).status, AMBIGUOUS)

    def test_type_mismatch_blocks(self):
        resolver = resolver_for(build_scene())
        ref = Ref(root='skeleton', name='base_jnt', type='transform', rel='base_jnt')
        self.assertEqual(resolver.resolve(ref).status, BLOCKED)

    def test_missing_reports(self):
        resolver = resolver_for(build_scene())
        ref = Ref(root='skeleton', name='ghost_jnt', type='joint', rel='')
        self.assertEqual(resolver.resolve(ref).status, MISSING)


class CaptureApplyRevertTests(unittest.TestCase):
    def test_capture_creates_rows_without_mutation(self):
        scene = build_scene()
        before = scene.snapshot()
        layer = capture_skeleton(scene)
        self.assertTrue(layer.rows)
        self.assertEqual(scene.snapshot(), before)
        kinds = {row.kind for row in layer.rows}
        self.assertIn('joint', kinds)

    def test_apply_creates_nodes_and_revert_restores_exactly(self):
        source = build_scene()
        layer = capture_skeleton(source)
        target = empty_scene()
        before = target.snapshot()
        with tempfile.TemporaryDirectory() as folder:
            report = apply_mod.apply_rows(target, [layer], resolver_for(target),
                                          options={'journal_dir': folder})
            self.assertTrue(report.applied)
            self.assertEqual(len(report.skipped), 0)
            self.assertTrue(target.exists(SKELETON + '|base_jnt'))
            self.assertTrue(target.exists(SKELETON + '|base_jnt|upper_jnt'))
            self.assertNotEqual(target.snapshot(), before)
            result = journal.revert(target, report.journal_path)
            self.assertEqual(result['failed'], [])
            self.assertEqual(target.snapshot(), before)

    def test_pose_flag_controls_values(self):
        source = build_scene()
        layer = capture_skeleton(source)
        for row in layer.rows:
            row.pose = False
        target = empty_scene()
        with tempfile.TemporaryDirectory() as folder:
            report = apply_mod.apply_rows(target, [layer], resolver_for(target),
                                          options={'journal_dir': folder})
            path = SKELETON + '|base_jnt'
            self.assertEqual(target.get_attr(path + '.translate'), [0.0, 0.0, 0.0])
            journal.revert(target, report.journal_path)
            for row in layer.rows:
                row.pose = True
            report = apply_mod.apply_rows(target, [layer], resolver_for(target),
                                          options={'journal_dir': folder})
            self.assertEqual(target.get_attr(path + '.translate'), [0.0, 1.0, 0.0])
            self.assertEqual(target.get_attr(path + '.jointOrient'), [0.0, 0.0, 0.0])
            journal.revert(target, report.journal_path)
            self.assertFalse(target.exists(path))

    def test_never_overwrites_driven_destination(self):
        scene = build_scene()
        destination = SKELETON + '|base_jnt'
        scene.set_attr(destination + '.translateX', 0.0)
        scene.add(SYSTEM + '|driver_grp', 'transform', SYSTEM,
                  attrs={'translateX': 1.0}, types={'translateX': 'double'})
        scene.add(SYSTEM + '|other_grp', 'transform', SYSTEM,
                  attrs={'translateX': 2.0}, types={'translateX': 'double'})
        scene.connect(SYSTEM + '|other_grp.translateX', destination + '.translateX')
        row = Row(id='connection:driver->base', kind='connection',
                  structure={'source': {'ref': Ref(root='system', name='driver_grp',
                                                  type='transform',
                                                  rel='driver_grp').to_dict(),
                                        'attr': 'translateX'},
                             'destination': {'ref': Ref(root='skeleton', name='base_jnt',
                                                        type='joint',
                                                        rel='base_jnt').to_dict(),
                                             'attr': 'translateX'}})
        layer = Layer(id='L', tab=3, scope='system', rows=[row])
        before = scene.snapshot()
        with tempfile.TemporaryDirectory() as folder:
            report = apply_mod.apply_rows(scene, [layer], resolver_for(scene),
                                          options={'journal_dir': folder})
            self.assertEqual(report.applied, [])
            self.assertEqual(report.skipped[0]['status'], BLOCKED)
            self.assertEqual(scene.snapshot(), before)

    def test_locked_value_is_blocked(self):
        source = build_scene()
        layer = capture_skeleton(source)
        for row in layer.rows:
            row.pose = True
        target = build_scene()
        target.set_locked(SKELETON + '|base_jnt.translate', True)
        before = target.snapshot()
        with tempfile.TemporaryDirectory() as folder:
            report = apply_mod.apply_rows(target, [layer], resolver_for(target),
                                          options={'journal_dir': folder})
            blocked = [item for item in report.skipped if item['status'] == BLOCKED]
            self.assertTrue(blocked)
            self.assertEqual(target.snapshot(), before)

    def _exploding(self):
        source = build_scene()
        layer = capture_skeleton(source)
        target = empty_scene()

        class Exploding(FakeScene):
            def set_attr(self, plug, value, type=None):
                if plug.endswith('.translate'):
                    raise RuntimeError('simulated failure')
                return FakeScene.set_attr(self, plug, value, type)

        exploding = Exploding()
        exploding.nodes = target.nodes
        exploding.links = target.links
        for row in layer.rows:
            row.pose = True
        return exploding, layer

    def test_failure_rolls_back_and_marks_journal(self):
        exploding, layer = self._exploding()
        before = exploding.snapshot()
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(RuntimeError):
                apply_mod.apply_rows(exploding, [layer], resolver_for(exploding),
                                     options={'journal_dir': folder,
                                              'on_error': 'rollback'})
            self.assertEqual(exploding.snapshot(), before)
            journals = journal.Journal.list_journals(folder)
            self.assertTrue(journals)
            self.assertTrue(journal.Journal.load(journals[0]).reverted)

    def test_failure_skips_the_row_by_default(self):
        """One failing row must not throw a whole run away.

        Three real Applies lost all 520 rows to a single exception before the
        default changed to skipping.
        """
        exploding, layer = self._exploding()
        with tempfile.TemporaryDirectory() as folder:
            report = apply_mod.apply_rows(exploding, [layer], resolver_for(exploding),
                                          options={'journal_dir': folder})
            # The run keeps going: rows that do not fail still land.
            self.assertTrue(report.applied)
            self.assertTrue(report.skipped)
            self.assertTrue(all(item['status'] == BLOCKED for item in report.skipped))
            self.assertTrue(any('apply failed' in item['reason'] for item in report.skipped))
            journals = journal.Journal.list_journals(folder)
            self.assertTrue(journals)
            self.assertFalse(journal.Journal.load(journals[0]).reverted)

    def test_revert_refuses_after_manual_undo(self):
        source = build_scene()
        layer = capture_skeleton(source)
        target = empty_scene()
        with tempfile.TemporaryDirectory() as folder:
            report = apply_mod.apply_rows(target, [layer], resolver_for(target),
                                          options={'journal_dir': folder})
            target.undo_last()
            with self.assertRaises(journal.JournalError):
                journal.revert(target, report.journal_path)
            forced = journal.revert(target, report.journal_path, force=True)
            self.assertTrue(forced['forced'])

    def test_revert_refuses_when_already_reverted(self):
        source = build_scene()
        layer = capture_skeleton(source)
        target = empty_scene()
        with tempfile.TemporaryDirectory() as folder:
            report = apply_mod.apply_rows(target, [layer], resolver_for(target),
                                          options={'journal_dir': folder})
            journal.revert(target, report.journal_path)
            with self.assertRaises(journal.JournalError):
                journal.revert(target, report.journal_path)

    def test_backup_copy_is_optional(self):
        source = build_scene()
        layer = capture_skeleton(source)
        target = empty_scene()
        with tempfile.TemporaryDirectory() as folder:
            backup = os.path.join(folder, 'before.ma')
            report = apply_mod.apply_rows(target, [layer], resolver_for(target),
                                          options={'journal_dir': folder,
                                                   'backup_scene_path': backup})
            self.assertEqual(target.saved_copies, [backup])
            self.assertEqual(report.backup_path, backup)


class DependencyTests(unittest.TestCase):
    def test_order_follows_requires(self):
        first = Layer(id='L01', tab=1, scope='skeleton')
        second = Layer(id='L02', tab=2, scope='skeleton', requires=['L01'])
        ordered = apply_mod.order_layers([second, first])
        self.assertEqual([layer.id for layer in ordered], ['L01', 'L02'])

    def test_missing_dependency_is_reported(self):
        layer = capture_skeleton(build_scene(), 'L02')
        layer.requires = ['L01']
        statuses = apply_mod.resolve_statuses(build_scene(), [layer],
                                              resolver_for(build_scene()))
        self.assertTrue(all(item['status'] == DEPENDENCY_MISSING
                            for item in statuses.values()))


class RelationTests(unittest.TestCase):
    def _apply(self, scene, row, folder):
        layer = Layer(id='L', tab=3, scope='skeleton', rows=[row])
        return apply_mod.apply_rows(scene, [layer], resolver_for(scene),
                                    options={'journal_dir': folder})

    def test_constraint_apply_and_revert(self):
        scene = build_scene()
        row = Row(id='constraint:c1', kind='constraint',
                  ref=Ref(root='system', name='c1', type='parentConstraint', rel='c1'),
                  structure={'type': 'parentConstraint', 'name': 'c1',
                             'destination': Ref(root='skeleton', name='base_jnt',
                                                type='joint', rel='base_jnt').to_dict(),
                             'targets': [{'ref': Ref(root='system', name='handle_grp',
                                                      type='transform',
                                                      rel='handle_grp').to_dict(),
                                          'weight': 1.0}],
                             'axes': {'translate': ['x', 'y', 'z'],
                                      'rotate': ['x', 'y', 'z']},
                             'settings': {}, 'offset_policy': 'stored'})
        before = scene.snapshot()
        with tempfile.TemporaryDirectory() as folder:
            report = self._apply(scene, row, folder)
            self.assertEqual(len(report.applied), 1)
            self.assertTrue(scene.list_type('parentConstraint'))
            journal.revert(scene, report.journal_path)
            self.assertEqual(scene.snapshot(), before)

    def test_ik_handle_apply_and_revert(self):
        scene = build_scene()
        row = Row(id='ik_handle:h1', kind='ik_handle',
                  ref=Ref(root='system', name='h1', type='ikHandle', rel='h1'),
                  structure={'solver': 'ikRPsolver',
                             'start': Ref(root='skeleton', name='base_jnt', type='joint',
                                          rel='base_jnt').to_dict(),
                             'end': Ref(root='skeleton', name='upper_jnt', type='joint',
                                        rel='base_jnt|upper_jnt').to_dict(),
                             'parent': Ref(root='system', name='handle_grp',
                                           type='transform', rel='handle_grp').to_dict(),
                             'attrs': {}})
        before = scene.snapshot()
        with tempfile.TemporaryDirectory() as folder:
            report = self._apply(scene, row, folder)
            self.assertEqual(len(report.applied), 1)
            self.assertTrue(scene.list_type('ikHandle'))
            journal.revert(scene, report.journal_path)
            self.assertEqual(scene.snapshot(), before)

    def test_driven_key_apply_and_revert(self):
        scene = build_scene()
        row = Row(id='driven_key:d1', kind='driven_key',
                  structure={'driver': {'ref': Ref(root='system', name='handle_grp',
                                                  type='transform',
                                                  rel='handle_grp').to_dict(),
                                        'attr': 'rotateX'},
                             'driven': {'ref': Ref(root='skeleton', name='base_jnt',
                                                   type='joint', rel='base_jnt').to_dict(),
                                        'attr': 'rotateX'},
                             'keys': [{'driver_value': -45.0, 'value': -45.0},
                                      {'driver_value': 0.0, 'value': 0.0}]})
        before = scene.snapshot()
        with tempfile.TemporaryDirectory() as folder:
            report = self._apply(scene, row, folder)
            self.assertEqual(len(report.applied), 1)
            curve = scene.anim_curve(SKELETON + '|base_jnt.rotateX')
            self.assertIsNotNone(curve)
            journal.revert(scene, report.journal_path)
            self.assertEqual(scene.snapshot(), before)

    def test_driven_key_blocked_when_curve_exists(self):
        scene = build_scene()
        scene.driven_key(SYSTEM + '|handle_grp.rotateX',
                         SKELETON + '|base_jnt.rotateX',
                         [{'driver_value': 0.0, 'value': 0.0}])
        row = Row(id='driven_key:d1', kind='driven_key',
                  structure={'driver': {'ref': Ref(root='system', name='handle_grp',
                                                  type='transform',
                                                  rel='handle_grp').to_dict(),
                                        'attr': 'rotateX'},
                             'driven': {'ref': Ref(root='skeleton', name='base_jnt',
                                                   type='joint', rel='base_jnt').to_dict(),
                                        'attr': 'rotateX'},
                             'keys': [{'driver_value': 1.0, 'value': 1.0}]})
        with tempfile.TemporaryDirectory() as folder:
            report = self._apply(scene, row, folder)
            self.assertEqual(report.applied, [])
            self.assertEqual(report.skipped[0]['status'], BLOCKED)


class StoreTests(unittest.TestCase):
    def test_layer_and_manifest_roundtrip(self):
        layer = capture_skeleton(build_scene())
        with tempfile.TemporaryDirectory() as folder:
            store.write_layer(folder, layer)
            manifest = store.update_manifest(folder, layer, ROOTS, profile='generic')
            self.assertEqual(manifest.layers[0]['id'], layer.id)
            again = store.read_layer(os.path.join(folder, layer.file))
            self.assertEqual([row.id for row in again.rows], [row.id for row in layer.rows])
            self.assertEqual(store.read_manifest(folder).roots, ROOTS)
            self.assertEqual(len(store.list_layer_files(folder)), 1)

    def test_write_is_atomic_no_temp_left(self):
        layer = capture_skeleton(build_scene())
        with tempfile.TemporaryDirectory() as folder:
            store.write_layer(folder, layer)
            leftovers = [name for name in os.listdir(folder) if name.endswith('.tmp')]
            self.assertEqual(leftovers, [])


class AdapterTests(unittest.TestCase):
    def test_v1_conversion(self):
        data = {'format': 'maya_skeleton_constraints', 'version': 1,
                'constraints': [{'joint': SKELETON + '|base_jnt', 'name': 'c1',
                                 'type': 'parentConstraint',
                                 'targets': [{'node': SYSTEM + '|handle_grp',
                                              'weight': 1.0, 'offsets': {}}],
                                 'axes': {'translate': ['x'], 'rotate': []},
                                 'settings': {}}],
                'controllers': [{'path': SYSTEM + '|handle_grp', 'curves': [],
                                 'transforms': {'translate': [0.0, 0.0, 0.0]},
                                 'attributes': []}],
                'skipped': []}
        layer = constraint_json_v1.convert(data, ROOTS, source_path='x.json')
        self.assertEqual({row.kind for row in layer.rows}, {'constraint', 'controller'})
        self.assertTrue(all(row.use for row in layer.rows))
        self.assertEqual(layer.rows[0].source['format'], 'maya_skeleton_constraints')

    def test_three_group_rows_are_unchecked(self):
        data = {'format': 'maya_three_group_constraints', 'version': 1,
                'constraints': [{'joint': SYSTEM + '|handle_grp', 'name': 'c2',
                                 'type': 'pointConstraint',
                                 'targets': [{'node': SKELETON + '|base_jnt',
                                              'weight': 1.0}],
                                 'axes': {'translate': ['x', 'y', 'z']},
                                 'settings': {}}],
                'controllers': []}
        layer = three_group.convert(data, ROOTS)
        self.assertTrue(layer.rows)
        self.assertFalse(any(row.use for row in layer.rows))

    def test_wrong_format_rejected(self):
        with self.assertRaises(SchemaError):
            constraint_json_v1.convert({'format': 'other', 'version': 1}, ROOTS)


class SelectionCaptureTests(unittest.TestCase):
    def test_selected_node_only(self):
        scene = build_scene()
        layer = capture_mod.capture_paths(
            scene, resolver_for(scene), [SKELETON + '|base_jnt'], ('joint', 'transform'),
            'S1', 1, 'skeleton', include_descendants=False)
        self.assertEqual([row.ref.name for row in layer.rows], ['base_jnt'])

    def test_selected_node_with_children(self):
        scene = build_scene()
        layer = capture_mod.capture_paths(
            scene, resolver_for(scene), [SKELETON + '|base_jnt'], ('joint', 'transform'),
            'S1', 1, 'skeleton', include_descendants=True)
        self.assertEqual(sorted(row.ref.name for row in layer.rows),
                         ['base_jnt', 'upper_jnt'])

    def test_selection_refs_resolve(self):
        scene = build_scene()
        resolver = resolver_for(scene)
        layer = capture_mod.capture_paths(
            scene, resolver, [SKELETON + '|base_jnt'], ('joint', 'transform'),
            'S1', 1, 'skeleton')
        self.assertTrue(layer.rows)
        for row in layer.rows:
            self.assertEqual(resolver.resolve(row.ref).status, OK)

    def test_selection_outside_root_is_not_captured(self):
        scene = build_scene()
        layer = capture_mod.capture_paths(
            scene, resolver_for(scene), ['|not_in_scene'], ('joint', 'transform'),
            'S1', 1, 'skeleton')
        self.assertEqual(layer.rows, [])


class MayaSceneFlagTests(unittest.TestCase):
    """Real maya.cmds refuses a None flag value, so optional flags are omitted.

    FakeScene accepts any optional argument, which is why the core tests cannot
    see this class of bug: scan and register both failed in Maya with "Could not
    retrieve argument from argument list" while every offline test passed.
    """

    def test_stub_reproduces_the_maya_error(self):
        with maya_scene_stub() as (_scene, cmds):
            with self.assertRaises(TypeError) as caught:
                cmds.listRelatives('|a', children=True, type=None)
        self.assertIn('Could not retrieve argument from argument list', str(caught.exception))

    def test_optional_flags_are_omitted(self):
        with maya_scene_stub(shapes=['locatorShape1']) as (scene, _cmds):
            self.assertEqual(scene.children('|a'), [])
            self.assertEqual(scene.descendants('|a'), [])
            self.assertIsNone(scene.shape_attr('|a', 'locator', 'localScale'))
            scene.set_shape_attr('|a', 'locator', 'localScale', [1.0, 1.0, 1.0])
            scene.create_curve('|a', {'degree': 1,
                                      'points': [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]]})
            scene.make_constraint('poleVectorConstraint', ['|t'], '|h', name=None)
            scene.ik_handle('|a', '|b', 'ikRPsolver', 'h1')
            scene.create_node('transform', 'n1')
            scene.set_attr('|a.translateX', 1.0)
            scene.set_attr('|a.translate', [1.0, 2.0, 3.0])

    def test_driven_key_builds_the_curve_without_none_flags(self):
        with maya_scene_stub() as (scene, cmds):
            scene.driven_key('|a.rotateX', '|b.rotateY',
                             [{'driver_value': 0.0, 'value': 0.0},
                              {'driver_value': 1.0, 'value': 1.0,
                               'in_tangent': None, 'out_tangent': None}])
            curves = list(sys.modules['maya.api.OpenMayaAnim'].curves)
        created = [call for call in cmds.calls if call[0] == 'createNode']
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0][1][0], 'animCurveUA')
        self.assertEqual(len(curves), 1)
        self.assertEqual(curves[0].keys, [(0.0, 0.0), (1.0, 1.0)])
        connects = [call for call in cmds.calls if call[0] == 'connectAttr']
        self.assertEqual(len(connects), 2)
        # A missing tangent keeps the curve default, so no flag is sent at all.
        self.assertEqual([call for call in cmds.calls if call[0] == 'keyTangent'], [])

    def test_driven_key_keeps_curve_type_and_infinity(self):
        with maya_scene_stub() as (scene, cmds):
            scene.driven_key('|a.rotateX', '|b.rotateY',
                             [{'driver_value': 0.0, 'value': 0.0}],
                             'animCurveUL', 1, 2)
        created = [call for call in cmds.calls if call[0] == 'createNode']
        self.assertEqual(created[0][1][0], 'animCurveUL')
        written = [call[1][0] for call in cmds.calls if call[0] == 'setAttr']
        self.assertEqual(written, ['b_rotateY.preInfinity', 'b_rotateY.postInfinity'])

    def test_curve_keys_are_read_when_the_anim_module_is_aliased(self):
        # A Maya build can expose maya.api.OpenMayaAnim as an attribute of the
        # maya.api package that points at OpenMaya, which makes
        # "import maya.api.OpenMayaAnim as oma" bind the wrong module.
        with maya_scene_stub(alias_anim_module=True) as (scene, _cmds):
            sys.modules['maya.api.OpenMayaAnim'].seeded_keys = [(0.0, 0.0),
                                                               (45.0, 0.5)]
            keys = scene._curve_keys('|b.rotateY')
        self.assertEqual([(key['driver_value'], key['value']) for key in keys],
                         [(0.0, 0.0), (45.0, 0.5)])

    def test_driven_key_is_written_when_the_anim_module_is_aliased(self):
        with maya_scene_stub(alias_anim_module=True) as (scene, _cmds):
            scene.driven_key('|a.rotateX', '|b.rotateY',
                             [{'driver_value': 0.0, 'value': 0.0},
                              {'driver_value': 45.0, 'value': 0.5}])
            curves = list(sys.modules['maya.api.OpenMayaAnim'].curves)
        self.assertEqual(len(curves), 1)
        self.assertEqual(curves[0].keys, [(0.0, 0.0), (45.0, 0.5)])

    def test_add_attr_drops_none_limits(self):
        with maya_scene_stub() as (scene, cmds):
            scene.add_attr('|a', {'name': 'weight', 'type': 'double',
                                  'minimum': None, 'maximum': None, 'value': 1.0})
        add = [call for call in cmds.calls if call[0] == 'addAttr']
        self.assertEqual(len(add), 1)
        self.assertEqual(add[0][2]['attributeType'], 'double')
        self.assertNotIn('minValue', add[0][2])
        self.assertNotIn('maxValue', add[0][2])

    def test_add_attr_rejects_enum_without_values(self):
        with maya_scene_stub() as (scene, _cmds):
            with self.assertRaises(ValueError):
                scene.add_attr('|a', {'name': 'mode', 'type': 'enum', 'enum': ''})

    def test_type_filter_is_still_sent(self):
        with maya_scene_stub() as (scene, cmds):
            scene.children('|a', type='poleVectorConstraint')
            scene.descendants('|a', type='joint')
        self.assertEqual(cmds.calls[-2][2].get('type'), 'poleVectorConstraint')
        self.assertEqual(cmds.calls[-1][2].get('type'), 'joint')


class ShortNameRefTests(unittest.TestCase):
    """A ref must always carry a usable root, even from a short name query."""

    def test_path_outside_every_root_is_captured_as_a_path(self):
        scene = build_scene()
        scene.add('|elsewhere', 'transform')
        scene.add('|elsewhere|jnt', 'joint', '|elsewhere')
        scene.add('|elsewhere|ik1', 'ikHandle', '|elsewhere',
                  extra={'solver': 'ikRPsolver', 'start': '|elsewhere|jnt',
                         'end': '|elsewhere|jnt', 'attrs': {}})
        roots = dict(ROOTS, outside='|outside')
        resolver = Resolver(scene, roots, ALIASES)
        layer = capture_mod.capture_paths(scene, resolver, ['|elsewhere|ik1'],
                                          ('ik_handle',), 'S3', 3, 'outside',
                                          include_descendants=False)
        self.assertTrue(layer.rows, layer.note)
        for end in ('start', 'end'):
            self.assertEqual(layer.rows[0].structure[end], {'path': '|elsewhere|jnt'})

    def test_short_name_from_a_query_is_canonicalised(self):
        class AliasScene(FakeScene):
            def long(self, name):
                return {'base_jnt': SKELETON + '|base_jnt'}.get(name) or FakeScene.long(self, name)

        scene = AliasScene()
        base = build_scene()
        scene.nodes = base.nodes
        scene.links = base.links
        handle = SYSTEM + '|handle_grp|ik1'
        scene.add(handle, 'ikHandle', SYSTEM + '|handle_grp',
                  extra={'solver': 'ikRPsolver', 'start': 'base_jnt',
                         'end': SKELETON + '|base_jnt|upper_jnt', 'attrs': {}})
        resolver = Resolver(scene, ROOTS, ALIASES)
        layer = capture_mod.capture_paths(scene, resolver, [handle], ('ik_handle',),
                                          'S3', 3, 'system', include_descendants=False)
        self.assertTrue(layer.rows, layer.note)
        ref = layer.rows[0].structure['start']
        self.assertEqual(ref['root'], 'skeleton')
        self.assertEqual(ref['rel'], 'base_jnt')


class ConstraintCaptureTests(unittest.TestCase):
    """A constraint node must be captured as a constraint row."""

    def test_constraint_node_is_not_captured_as_an_ik_handle(self):
        scene = build_scene()
        scene.add(SYSTEM + '|handle_grp|pc1', 'pointConstraint', SYSTEM + '|handle_grp',
                  extra={'targets': [SYSTEM + '|handle_grp'],
                         'destination': SKELETON + '|base_jnt',
                         'axes': {}, 'settings': {}, 'aliases': ['handle_grp_w0'],
                         'indices': [0]})
        layer = capture_mod.capture_paths(scene, resolver_for(scene),
                                          [SYSTEM + '|handle_grp|pc1'], ('constraint',),
                                          'S3', 3, 'system', include_descendants=False)
        self.assertTrue(layer.rows, layer.note)
        self.assertEqual(layer.rows[0].kind, 'constraint')
        self.assertIn('targets', layer.rows[0].structure)


class BoundaryNodeTests(unittest.TestCase):
    """A node outside every configured root is stored as a path, not a broken ref."""

    def _scene_with_constraint(self):
        scene = build_scene()
        scene.add('|outside', 'transform')
        scene.add('|outside|ctl', 'transform', '|outside')
        scene.add(SYSTEM + '|handle_grp|pc1', 'pointConstraint', SYSTEM + '|handle_grp',
                  extra={'targets': ['|outside|ctl'],
                         'destination': SKELETON + '|base_jnt',
                         'axes': {}, 'settings': {}, 'aliases': ['ctl_w0'], 'indices': [0]})
        return scene

    def _capture_constraint(self, scene):
        return capture_mod.capture_paths(scene, resolver_for(scene),
                                          [SYSTEM + '|handle_grp|pc1'], ('constraint',),
                                          'S3', 3, 'system', include_descendants=False)

    def test_target_outside_every_root_is_captured_as_a_path(self):
        scene = self._scene_with_constraint()
        layer = self._capture_constraint(scene)
        self.assertTrue(layer.rows, layer.note)
        self.assertEqual(layer.rows[0].structure['targets'][0]['ref'], {'path': '|outside|ctl'})

    def test_boundary_target_is_ok_while_it_exists(self):
        scene = self._scene_with_constraint()
        layer = self._capture_constraint(scene)
        statuses = apply_mod.resolve_statuses(scene, [layer], resolver_for(scene))
        self.assertEqual(statuses[layer.rows[0].id]['status'], OK)

    def test_boundary_target_reports_missing_when_it_is_gone(self):
        scene = self._scene_with_constraint()
        layer = self._capture_constraint(scene)
        scene.delete(['|outside|ctl'])
        statuses = apply_mod.resolve_statuses(scene, [layer], resolver_for(scene))
        status = statuses[layer.rows[0].id]
        self.assertEqual(status['status'], MISSING)
        self.assertIn('outside every root', status['reason'])

    def test_pole_vector_outside_every_root_is_captured_as_a_path(self):
        scene = build_scene()
        scene.add('|outside', 'transform')
        scene.add('|outside|pv', 'transform', '|outside')
        handle = SYSTEM + '|handle_grp|ik1'
        scene.add(handle, 'ikHandle', SYSTEM + '|handle_grp',
                  extra={'solver': 'ikRPsolver', 'start': SKELETON + '|base_jnt',
                         'end': SKELETON + '|base_jnt|upper_jnt', 'attrs': {}})
        scene.add(handle + '|pvc1', 'poleVectorConstraint', handle,
                  extra={'targets': ['|outside|pv'], 'destination': handle,
                         'axes': {}, 'settings': {}, 'aliases': ['pv_w0'], 'indices': [0]})
        layer = capture_mod.capture_paths(scene, resolver_for(scene), [handle],
                                          ('ik_handle',), 'S3', 3, 'system',
                                          include_descendants=False)
        self.assertTrue(layer.rows, layer.note)
        self.assertEqual(layer.rows[0].structure['pole_vector']['ref'], {'path': '|outside|pv'})
        statuses = apply_mod.resolve_statuses(scene, [layer], resolver_for(scene))
        self.assertEqual(statuses[layer.rows[0].id]['status'], OK)


class UserAttributeTests(unittest.TestCase):
    """A custom attribute that cannot be recreated is blocked, never guessed.

    Maya 2027 accepts addAttr with an empty enumName, so blocking an enum whose
    entries could not be read is this tool's policy, not a Maya limit.
    """

    def _layer(self, spec):
        row = Row(id='joint:skeleton:base_jnt', kind='joint',
                  ref=Ref(root='skeleton', name='base_jnt', type='joint', rel='base_jnt'),
                  structure={'locks': {}, 'user_attrs': [spec]})
        return row, Layer(id='L', tab=1, scope='skeleton', rows=[row])

    def test_enum_without_values_is_unsupported(self):
        scene = build_scene()
        row, layer = self._layer({'name': 'mode', 'type': 'enum', 'enum': ''})
        statuses = apply_mod.resolve_statuses(scene, [layer], resolver_for(scene))
        self.assertEqual(statuses[row.id]['status'], UNSUPPORTED)
        self.assertIn('enum', statuses[row.id]['reason'])

    def test_attribute_without_type_is_unsupported(self):
        scene = build_scene()
        row, layer = self._layer({'name': 'mode'})
        statuses = apply_mod.resolve_statuses(scene, [layer], resolver_for(scene))
        self.assertEqual(statuses[row.id]['status'], UNSUPPORTED)

    def test_enum_with_values_applies(self):
        scene = empty_scene()
        _row, layer = self._layer({'name': 'mode', 'type': 'enum', 'enum': 'off:on',
                                   'value': 1})
        with tempfile.TemporaryDirectory() as folder:
            report = apply_mod.apply_rows(scene, [layer], resolver_for(scene),
                                          options={'journal_dir': folder})
            self.assertEqual(len(report.applied), 1)
            self.assertEqual(report.skipped, [])
            self.assertEqual(scene.get_attr(SKELETON + '|base_jnt.mode'), 1)


class SelectionRegistrationTests(unittest.TestCase):
    """Unregister undoes Register selection and nothing else."""

    def _row(self, root, name, rel):
        return Row(id='{}:{}'.format(root, name), kind='joint',
                   ref=Ref(root=root, name=name, type='joint', rel=rel))

    def _layers(self):
        return [Layer(id='S1_rig', tab=1, scope='rig',
                      rows=[self._row('rig', 'base_jnt', 'base_jnt')]),
                Layer(id='S2_rig', tab=2, scope='rig',
                      rows=[self._row('rig', 'ctl', 'LEG_GRP|ctl')]),
                Layer(id='L1_rig', tab=1, scope='rig',
                      rows=[self._row('rig', 'base_jnt', 'base_jnt')]),
                Layer(id='S1_other', tab=1, scope='other',
                      rows=[self._row('other', 'leg_jnt', 'leg_jnt')]),
                Layer(id='imported', tab=3, scope='rig',
                      rows=[self._row('rig', 'base_jnt', 'base_jnt')])]

    def _one(self, rel='base_jnt'):
        return [Layer(id='S1_rig', tab=1, scope='rig',
                      rows=[self._row('rig', 'base_jnt', rel)])]

    def test_layer_id_format(self):
        self.assertEqual(registration.selection_layer_id(3, 'arm'), 'S3_arm')

    def test_the_channel_layer_id_sorts_after_the_tab_layers(self):
        # Register selection lists the channel state last, so its id has to sort
        # after every per-tab layer of the same root.
        self.assertEqual(registration.channels_layer_id('arm'), 'S6_arm_channels')
        self.assertGreater(registration.channels_layer_id('arm'),
                           registration.selection_layer_id(6, 'arm'))

    def test_the_channel_kind_belongs_to_the_last_tab(self):
        self.assertEqual(tab_for_kinds(('channels',)), 6)

    def test_only_registered_layers_containing_the_selection_are_removed(self):
        layers = self._layers()
        registered = {'S1_rig': 'rig', 'S2_rig': 'rig', 'S1_other': 'other'}
        kept, removed, dropped = registration.unregister(
            layers, registered, ['|rig|base_jnt'], {'rig'})
        self.assertEqual(removed, ['S1_rig'])
        self.assertEqual([layer.id for layer in kept],
                         ['S2_rig', 'L1_rig', 'S1_other', 'imported'])
        self.assertEqual(dropped, [])

    def test_relative_path_tail_matches_without_the_root_row(self):
        layers = self._layers()
        registered = {'S1_rig': 'rig', 'S2_rig': 'rig', 'S1_other': 'other'}
        _kept, removed, _dropped = registration.unregister(
            layers, registered, ['|SYSTEM_GRP|LEG_GRP|ctl'], {'rig'})
        self.assertEqual(removed, ['S2_rig'])

    def test_auto_root_is_dropped_only_when_unused(self):
        kept, removed, dropped = registration.unregister(
            self._one(), {'S1_rig': 'rig'}, ['|rig|base_jnt'], {'rig'})
        self.assertEqual(removed, ['S1_rig'])
        self.assertEqual(kept, [])
        self.assertEqual(dropped, ['rig'])

    def test_hand_added_root_is_never_dropped(self):
        _kept, _removed, dropped = registration.unregister(
            self._one(), {'S1_rig': 'rig'}, ['|rig|base_jnt'], set())
        self.assertEqual(dropped, [])

    def test_layer_that_is_not_registered_is_kept(self):
        kept, removed, dropped = registration.unregister(
            self._one(), {}, ['|rig|base_jnt'], {'rig'})
        self.assertEqual(removed, [])
        self.assertEqual([layer.id for layer in kept], ['S1_rig'])
        self.assertEqual(dropped, [])

    def test_leaf_name_matches_when_no_relative_path_is_stored(self):
        _kept, removed, _dropped = registration.unregister(
            self._one(rel=''), {'S1_rig': 'rig'}, ['|rig|base_jnt'], {'rig'})
        self.assertEqual(removed, ['S1_rig'])

    def test_unique_root_key_is_derived_and_made_unique(self):
        self.assertEqual(registration.unique_root_key('|rig|arm_grp', {}), 'arm_grp')
        self.assertEqual(registration.unique_root_key('|rig|arm-grp', {}), 'arm_grp')
        self.assertEqual(registration.unique_root_key('|rig|arm_grp',
                                                    {'arm_grp': '|x'}), 'arm_grp2')


    def test_unrelated_selection_removes_nothing(self):
        layers = self._layers()
        registered = {'S1_rig': 'rig', 'S2_rig': 'rig', 'S1_other': 'other'}
        kept, removed, dropped = registration.unregister(
            layers, registered, ['|ghost|node'], {'rig'})
        self.assertEqual(removed, [])
        self.assertEqual(len(kept), len(layers))
        self.assertEqual(dropped, [])


class DiffTests(unittest.TestCase):
    def test_pose_report_sorted_by_delta(self):
        before = {'a': [0.0, 0.0], 'b': [1.0, 1.0]}
        after = {'a': [0.0, 0.5], 'b': [1.0, 1.0]}
        rows = diff.pose_report(before, after)
        self.assertEqual(rows[0]['path'], 'a')
        self.assertTrue(rows[0]['changed'])
        self.assertFalse(rows[1]['changed'])

    def test_matrix_delta(self):
        self.assertAlmostEqual(diff.matrix_delta([0.0, 1.0], [0.0, 1.5]), 0.5)


class ImportRootsTests(unittest.TestCase):
    """An imported layer has to bring its root mapping back, or nothing applies.

    A layer stores paths relative to a root, so a file imported without its
    roots reports every row as blocked with 'unknown root key' and applies zero
    rows. That is the failure this class guards against.
    """

    def _layer(self, roots=None):
        scene = build_scene()
        layer = capture_skeleton(scene, 'L1_skeleton')
        if roots is not None:
            layer.roots = dict(roots)
        return scene, layer

    def test_layer_file_carries_its_roots(self):
        _scene, layer = self._layer({'skeleton': SKELETON})
        folder = tempfile.mkdtemp()
        store.write_layer(folder, layer)
        again = store.read_layer(os.path.join(folder, layer.file))
        self.assertEqual(again.roots, {'skeleton': SKELETON})

    def test_layer_without_roots_still_loads(self):
        data = layer_to_dict(capture_skeleton(build_scene(), 'old'))
        data.pop('roots', None)
        self.assertEqual(layer_from_dict(data).roots, {})

    def test_empty_root_path_rejected(self):
        data = layer_to_dict(capture_skeleton(build_scene(), 'bad'))
        data['roots'] = {'skeleton': ''}
        with self.assertRaises(SchemaError):
            layer_from_dict(data)

    def test_referenced_keys_cover_scope_rows_and_plug_specs(self):
        row = Row(id='connection:x', kind='connection',
                  structure={'source': {'ref': {'root': 'system', 'name': 'a',
                                                'type': 'transform', 'rel': 'a'},
                                         'attr': 'tx'},
                             'destination': {'ref': {'root': 'other', 'name': 'b',
                                                     'type': 'transform', 'rel': 'b'},
                                             'attr': 'tx'}})
        layer = Layer(id='C', scope='system', rows=[row])
        self.assertEqual(referenced_root_keys(layer), ['system', 'other'])

    def test_plan_adds_only_the_referenced_key(self):
        _scene, layer = self._layer()
        add, conflicts, unknown = registration.plan_import_roots(
            layer, {'skeleton': SKELETON, 'system': SYSTEM}, {})
        self.assertEqual(add, [('skeleton', SKELETON)])
        self.assertEqual(conflicts, [])
        self.assertEqual(unknown, [])

    def test_plan_keeps_an_existing_row_and_reports_a_conflict(self):
        _scene, layer = self._layer()
        add, conflicts, unknown = registration.plan_import_roots(
            layer, {'skeleton': SKELETON}, {'skeleton': '|other|skeleton_grp'})
        self.assertEqual(add, [])
        self.assertEqual(conflicts, [('skeleton', '|other|skeleton_grp', SKELETON)])
        self.assertEqual(unknown, [])

    def test_plan_reports_a_key_with_no_known_path(self):
        _scene, layer = self._layer()
        add, _conflicts, unknown = registration.plan_import_roots(layer, {}, {})
        self.assertEqual(add, [])
        self.assertEqual(unknown, ['skeleton'])

    def test_import_without_roots_blocks_every_row(self):
        scene, layer = self._layer()
        statuses = apply_mod.resolve_statuses(scene, [layer], Resolver(scene, {}, ALIASES))
        self.assertTrue(statuses)
        self.assertTrue(all(item['status'] == BLOCKED for item in statuses.values()),
                        statuses)

    def test_import_with_restored_roots_is_applicable(self):
        scene, layer = self._layer()
        statuses = apply_mod.resolve_statuses(scene, [layer], resolver_for(scene))
        self.assertTrue(statuses)
        self.assertTrue(all(item['status'] == OK for item in statuses.values()), statuses)

    def test_manifest_beside_an_old_file_supplies_the_roots(self):
        _scene, layer = self._layer()
        folder = tempfile.mkdtemp()
        data = layer_to_dict(layer)
        data.pop('roots', None)
        path = os.path.join(folder, 'old.json')
        store.atomic_write_json(path, data)
        store.update_manifest(folder, layer, ROOTS)
        again = store.read_layer(path)
        self.assertEqual(again.roots, {})
        self.assertEqual(store.roots_beside(path), ROOTS)
        add, _conflicts, unknown = registration.plan_import_roots(
            again, store.roots_beside(path), {})
        self.assertEqual(add, [('skeleton', SKELETON)])
        self.assertEqual(unknown, [])

    def test_manifest_file_is_not_a_layer(self):
        folder = tempfile.mkdtemp()
        store.update_manifest(folder, capture_skeleton(build_scene()), ROOTS)
        with self.assertRaises(SchemaError):
            store.read_layer(os.path.join(folder, store.MANIFEST_NAME))

    def test_roots_beside_is_empty_without_a_manifest(self):
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, 'lonely.json')
        store.atomic_write_json(path, layer_to_dict(capture_skeleton(build_scene())))
        self.assertEqual(store.roots_beside(path), {})


class BoundaryCreateTests(unittest.TestCase):
    """A boundary parent outside every root can be created by Apply.

    A layer stores paths relative to a root, so the group a root hangs under is
    not described by any row. Importing into a scene that does not have that
    group yet has to create it, and Revert has to remove it again.
    """

    def _boundary_rows(self, layer):
        return [row for row in layer.rows if row.structure.get('parent_boundary')]

    def test_missing_boundary_blocks_by_default(self):
        layer = capture_skeleton(build_scene())
        target = FakeScene()
        rows = self._boundary_rows(layer)
        self.assertTrue(rows)
        statuses = apply_mod.resolve_statuses(target, [layer], resolver_for(target))
        self.assertEqual(statuses[rows[0].id]['status'], MISSING)

    def test_missing_boundary_is_ok_when_creation_is_allowed(self):
        layer = capture_skeleton(build_scene())
        target = FakeScene()
        row = self._boundary_rows(layer)[0]
        statuses = apply_mod.resolve_statuses(target, [layer], resolver_for(target),
                                              options={'create_boundary': True})
        self.assertEqual(statuses[row.id]['status'], OK)
        self.assertIn('will create boundary parent', statuses[row.id]['reason'])
        self.assertFalse(target.exists(RIG), 'a status pass must not touch the scene')

    def test_apply_creates_the_boundary_and_revert_removes_it(self):
        layer = capture_skeleton(build_scene())
        target = FakeScene()
        before = target.snapshot()
        with tempfile.TemporaryDirectory() as folder:
            report = apply_mod.apply_rows(target, [layer], resolver_for(target),
                                          options={'journal_dir': folder,
                                                   'create_boundary': True})
            self.assertEqual(report.skipped, [])
            self.assertTrue(target.exists(RIG))
            self.assertTrue(target.exists(SKELETON + '|base_jnt'))
            result = journal.revert(target, report.journal_path)
            self.assertEqual(result['failed'], [])
            self.assertEqual(target.snapshot(), before)

    def test_existing_boundary_is_left_alone(self):
        layer = capture_skeleton(build_scene())
        target = empty_scene()
        with tempfile.TemporaryDirectory() as folder:
            report = apply_mod.apply_rows(target, [layer], resolver_for(target),
                                          options={'journal_dir': folder,
                                                   'create_boundary': True})
            self.assertEqual(report.skipped, [])
            self.assertEqual(target.node_type(RIG), 'transform')
            self.assertEqual(len([op for op in journal.Journal.load(
                report.journal_path).ops if op['path'] == RIG]), 0)

    def test_ensure_boundary_keeps_full_paths_when_long_is_ambiguous(self):
        from rig_layers.core.kinds import nodes as nodes_mod

        class AmbiguousScene(FakeScene):
            """A scene that hands back a short name and cannot resolve it."""

            def long(self, name):
                return ''

            def create_node(self, type, name, parent=None):
                return super().create_node(type, name, parent).rsplit('|', 1)[-1]

        scene = AmbiguousScene()
        with tempfile.TemporaryDirectory() as folder:
            handle = journal.Journal.start(folder, 'ambiguous')
            ctx = Context(scene=scene, resolver=Resolver(scene, {}, {}), journal=handle)
            result = nodes_mod._ensure_boundary(scene, '|outer|inner', ctx)
            handle.close()
            self.assertEqual(result, '|outer|inner')
            ops = journal.Journal.load(handle.path).ops
            self.assertEqual([op['path'] for op in ops], ['|outer', '|outer|inner'])
            self.assertEqual([op['parent'] for op in ops], ['', '|outer'])

    def test_ensure_boundary_creates_only_the_missing_levels(self):
        from rig_layers.core.kinds import nodes as nodes_mod
        scene = FakeScene()
        scene.add('|outer', 'transform')
        with tempfile.TemporaryDirectory() as folder:
            handle = journal.Journal.start(folder, 'boundary')
            ctx = Context(scene=scene, resolver=Resolver(scene, {}, {}), journal=handle)
            result = nodes_mod._ensure_boundary(scene, '|outer|inner|deep', ctx)
            handle.close()
            self.assertEqual(result, '|outer|inner|deep')
            self.assertEqual(scene.node_type('|outer|inner'), 'transform')
            self.assertEqual(scene.node_type('|outer|inner|deep'), 'transform')
            ops = journal.Journal.load(handle.path).ops
            self.assertEqual([op['path'] for op in ops],
                             ['|outer|inner', '|outer|inner|deep'])
            reverted = journal.revert(scene, handle.path)
            self.assertEqual(reverted['failed'], [])
            self.assertTrue(scene.exists('|outer'))
            self.assertFalse(scene.exists('|outer|inner'))


class StatusPassTests(unittest.TestCase):
    """Importing into an empty scene must not report every row as blocked.

    A status pass resolves against the scene as it is, so a parent that the
    same run creates would look missing. The status pass therefore knows which
    rows the run will create; Apply still resolves against the real scene.
    """

    def test_status_pass_counts_rows_created_in_the_same_run(self):
        layer = capture_skeleton(build_scene())
        target = FakeScene()
        statuses = apply_mod.resolve_statuses(target, [layer], resolver_for(target),
                                              options={'create_boundary': True})
        self.assertTrue(statuses)
        self.assertTrue(all(item['status'] == OK for item in statuses.values()), statuses)

    def test_status_pass_reports_a_parent_no_row_creates(self):
        layer = capture_skeleton(build_scene())
        target = FakeScene()
        child = [row for row in layer.rows if row.id.endswith('base_jnt')][0]
        statuses = apply_mod.resolve_statuses(target, [layer], resolver_for(target),
                                              row_ids=[child.id],
                                              options={'create_boundary': True})
        self.assertEqual(statuses[child.id]['status'], MISSING)

    def test_apply_does_not_assume_a_parent_it_never_creates(self):
        layer = capture_skeleton(build_scene())
        target = FakeScene()
        child = [row for row in layer.rows if row.id.endswith('base_jnt')][0]
        with tempfile.TemporaryDirectory() as folder:
            report = apply_mod.apply_rows(target, [layer], resolver_for(target),
                                          row_ids=[child.id],
                                          options={'journal_dir': folder,
                                                   'create_boundary': True})
            self.assertEqual(report.applied, [])
            self.assertEqual(report.skipped[0]['id'], child.id)
            self.assertFalse(target.exists(SKELETON + '|base_jnt'))


class ParentGroupTests(unittest.TestCase):
    """Missing parent groups are created, and a loop is reported instead of crashing.

    Maya refuses to parent a node under its own child with an exception, and an
    exception rolls the whole Apply back. That has to be a reported row.
    """

    def _child_row(self, rel='grp|child', parent_rel='grp'):
        return Row(id='transform:skeleton:{}'.format(rel), kind='transform',
                   ref=Ref(root='skeleton', name=rel.rsplit('|', 1)[-1],
                           type='transform', rel=rel),
                   structure={'parent_ref': {'root': 'skeleton',
                                             'name': parent_rel.rsplit('|', 1)[-1],
                                             'type': 'transform', 'rel': parent_rel}})

    def test_missing_parent_group_blocks_without_the_option(self):
        scene = build_scene()
        layer = Layer(id='P', scope='skeleton', rows=[self._child_row()])
        statuses = apply_mod.resolve_statuses(scene, [layer], resolver_for(scene))
        self.assertEqual(statuses[layer.rows[0].id]['status'], MISSING)

    def test_status_pass_reports_ok_when_the_group_will_be_created(self):
        scene = build_scene()
        layer = Layer(id='P', scope='skeleton', rows=[self._child_row()])
        statuses = apply_mod.resolve_statuses(scene, [layer], resolver_for(scene),
                                              options={'create_parents': True})
        self.assertEqual(statuses[layer.rows[0].id]['status'], OK)
        self.assertIn('will create parent group', statuses[layer.rows[0].id]['reason'])

    def test_missing_parent_group_is_created_and_reverted(self):
        scene = build_scene()
        before = scene.snapshot()
        layer = Layer(id='P', scope='skeleton', rows=[self._child_row()])
        with tempfile.TemporaryDirectory() as folder:
            report = apply_mod.apply_rows(scene, [layer], resolver_for(scene),
                                          options={'journal_dir': folder,
                                                   'create_parents': True})
            self.assertEqual(report.skipped, [])
            self.assertEqual(scene.node_type(SKELETON + '|grp'), 'transform')
            self.assertTrue(scene.exists(SKELETON + '|grp|child'))
            result = journal.revert(scene, report.journal_path)
            self.assertEqual(result['failed'], [])
            self.assertEqual(scene.snapshot(), before)

    def test_missing_root_group_is_created(self):
        scene = FakeScene()
        scene.add(RIG, 'transform')
        row = Row(id='transform:skeleton:base', kind='transform',
                  ref=Ref(root='skeleton', name='base', type='transform', rel='base'))
        layer = Layer(id='R', scope='skeleton', rows=[row])
        with tempfile.TemporaryDirectory() as folder:
            report = apply_mod.apply_rows(scene, [layer], resolver_for(scene),
                                          options={'journal_dir': folder,
                                                   'create_parents': True})
            self.assertEqual(report.skipped, [])
            self.assertTrue(scene.exists(SKELETON))
            self.assertTrue(scene.exists(SKELETON + '|base'))

    def test_existing_parent_group_is_not_recreated(self):
        scene = build_scene()
        scene.add(SKELETON + '|grp', 'transform', SKELETON)
        layer = Layer(id='P', scope='skeleton', rows=[self._child_row()])
        with tempfile.TemporaryDirectory() as folder:
            report = apply_mod.apply_rows(scene, [layer], resolver_for(scene),
                                          options={'journal_dir': folder,
                                                   'create_parents': True})
            self.assertEqual(report.skipped, [])
            created = [op['path'] for op in journal.Journal.load(report.journal_path).ops
                       if op['op'] == 'create']
            self.assertEqual(created, [SKELETON + '|grp|child'])

    def test_cycle_reparent_is_reported_not_fatal(self):
        scene = FakeScene()
        scene.add(RIG, 'transform')
        scene.add(SKELETON, 'transform', RIG)
        scene.add(SKELETON + '|a', 'transform', SKELETON)
        scene.add(SKELETON + '|a|b', 'transform', SKELETON + '|a')
        row = Row(id='transform:skeleton:a', kind='transform',
                  ref=Ref(root='skeleton', name='a', type='transform', rel='a'),
                  structure={'parent_ref': {'root': 'skeleton', 'name': 'b',
                                            'type': 'transform', 'rel': 'a|b'}})
        layer = Layer(id='C', scope='skeleton', rows=[row])
        statuses = apply_mod.resolve_statuses(scene, [layer], resolver_for(scene))
        self.assertEqual(statuses[row.id]['status'], BLOCKED)
        self.assertIn('own child', statuses[row.id]['reason'])
        with tempfile.TemporaryDirectory() as folder:
            report = apply_mod.apply_rows(scene, [layer], resolver_for(scene),
                                          options={'journal_dir': folder})
            self.assertEqual(report.applied, [])
            self.assertEqual(report.skipped[0]['status'], BLOCKED)
            self.assertEqual(scene.parent(SKELETON + '|a'), SKELETON)

    def test_leaf_name_match_under_another_parent_is_not_reused(self):
        scene = build_scene()
        scene.add(SKELETON + '|p', 'transform', SKELETON)
        scene.add(SKELETON + '|p|dup', 'transform', SKELETON + '|p')
        row = Row(id='transform:skeleton:p|q|dup', kind='transform',
                  ref=Ref(root='skeleton', name='dup', type='transform', rel='p|q|dup'),
                  structure={'parent_ref': {'root': 'skeleton', 'name': 'q',
                                            'type': 'transform', 'rel': 'p|q'}})
        layer = Layer(id='D', scope='skeleton', rows=[row])
        with tempfile.TemporaryDirectory() as folder:
            report = apply_mod.apply_rows(scene, [layer], resolver_for(scene),
                                          options={'journal_dir': folder,
                                                   'create_parents': True})
            self.assertEqual(report.skipped, [])
            self.assertTrue(scene.exists(SKELETON + '|p|q|dup'))
            self.assertEqual(scene.parent(SKELETON + '|p|dup'), SKELETON + '|p')
            self.assertEqual(len(report.notes), 1)
            self.assertIn(SKELETON + '|p|dup', report.notes[0])
            self.assertIn('note: ', report.to_text())

    def test_leaf_name_match_under_the_expected_parent_is_reused(self):
        scene = build_scene()
        scene.add(SKELETON + '|p', 'transform', SKELETON)
        scene.add(SKELETON + '|p|dup', 'transform', SKELETON + '|p')
        row = Row(id='transform:skeleton:p|dup', kind='transform',
                  ref=Ref(root='skeleton', name='dup', type='transform', rel=''),
                  structure={'parent_ref': {'root': 'skeleton', 'name': 'p',
                                            'type': 'transform', 'rel': 'p'}})
        layer = Layer(id='D', scope='skeleton', rows=[row])
        with tempfile.TemporaryDirectory() as folder:
            report = apply_mod.apply_rows(scene, [layer], resolver_for(scene),
                                          options={'journal_dir': folder})
            self.assertEqual(report.skipped, [])
            self.assertEqual(report.applied, [row.id])
            self.assertEqual(len([op for op in journal.Journal.load(
                report.journal_path).ops if op['op'] == 'create']), 0)

    def test_blocked_parent_does_not_duplicate_the_group(self):
        scene = FakeScene()
        scene.add(RIG, 'transform')
        scene.add(SKELETON, 'transform', RIG)
        scene.add(SKELETON + '|a', 'transform', SKELETON)
        scene.add(SKELETON + '|a|b', 'transform', SKELETON + '|a')
        parent_row = Row(id='transform:skeleton:a', kind='transform',
                         ref=Ref(root='skeleton', name='a', type='transform', rel='a'),
                         structure={'parent_ref': {'root': 'skeleton', 'name': 'b',
                                                   'type': 'transform', 'rel': 'a|b'}})
        child_row = Row(id='transform:skeleton:a|child', kind='transform',
                        ref=Ref(root='skeleton', name='child', type='transform',
                                rel='a|child'),
                        structure={'parent_ref': {'root': 'skeleton', 'name': 'a',
                                                  'type': 'transform', 'rel': 'a'}})
        layer = Layer(id='C', scope='skeleton', rows=[parent_row, child_row])
        with tempfile.TemporaryDirectory() as folder:
            report = apply_mod.apply_rows(scene, [layer], resolver_for(scene),
                                          options={'journal_dir': folder,
                                                   'create_parents': True})
            self.assertEqual(report.applied, [child_row.id])
            self.assertEqual(report.skipped[0]['id'], parent_row.id)
            self.assertTrue(scene.exists(SKELETON + '|a|child'))
            self.assertEqual(scene.parent(SKELETON + '|a'), SKELETON)


class IkHandleChainTests(unittest.TestCase):
    """A handle whose end joint is the start joint has to survive a round trip.

    The source rig really stores such handles: the end effector is a child of
    the start joint. Handing that joint to ``endEffector`` makes Maya fail with
    "<start> is not an ancestor of effector<n>", and that exception rolled a
    whole 520 row run back.
    """

    def _row(self, start_rel, end_rel):
        def spec(rel):
            return Ref(root='skeleton', name=rel.rsplit('|', 1)[-1], type='joint',
                       rel=rel).to_dict()
        return Row(id='ik_handle:h1', kind='ik_handle',
                   ref=Ref(root='system', name='h1', type='ikHandle', rel='h1'),
                   structure={'solver': 'ikSCsolver', 'start': spec(start_rel),
                              'end': spec(end_rel),
                              'parent': Ref(root='system', name='handle_grp',
                                            type='transform', rel='handle_grp').to_dict(),
                              'attrs': {}})

    def test_degenerate_chain_creates_the_effector_first(self):
        with maya_scene_stub() as (scene, cmds):
            created = []
            scene.ik_handle('|a', '|a', 'ikSCsolver', 'h1', created=created)
        made = [call for call in cmds.calls if call[0] == 'createNode']
        self.assertEqual(len(made), 1)
        self.assertEqual(made[0][1][0], 'ikEffector')
        self.assertEqual(made[0][2]['parent'], '|a')
        handles = [call for call in cmds.calls if call[0] == 'ikHandle']
        self.assertEqual(handles[0][2]['startJoint'], '|a')
        self.assertEqual(handles[0][2]['endEffector'], created[0])
        self.assertEqual(len(created), 1)

    def test_normal_chain_passes_the_joint(self):
        # Maya parents the effector under the joint before the node handed to
        # endEffector, which is what the source rig stores, so the end joint is
        # passed as it is.
        with maya_scene_stub() as (scene, cmds):
            created = []
            scene.ik_handle('|a', '|a|b', 'ikRPsolver', 'h1', created=created)
        self.assertEqual(created, [])
        self.assertEqual([call for call in cmds.calls if call[0] == 'createNode'], [])
        handles = [call for call in cmds.calls if call[0] == 'ikHandle']
        self.assertEqual(handles[0][2]['endEffector'], '|a|b')

    def test_effector_is_removed_when_the_handle_fails(self):
        with maya_scene_stub() as (scene, cmds):
            def refuse(*args, **kwargs):
                cmds._record('ikHandle', args, kwargs)
                raise RuntimeError('is not an ancestor of effector1')
            cmds.ikHandle = refuse
            with self.assertRaises(RuntimeError):
                scene.ik_handle('|a', '|a', 'ikSCsolver', 'h1')
        names = [call[0] for call in cmds.calls]
        self.assertIn('createNode', names)
        self.assertIn('delete', names)

    def test_degenerate_row_applies_and_reverts(self):
        scene = build_scene()
        before = scene.snapshot()
        row = self._row('base_jnt', 'base_jnt')
        layer = Layer(id='L', tab=3, scope='skeleton', rows=[row])
        with tempfile.TemporaryDirectory() as folder:
            report = apply_mod.apply_rows(scene, [layer], resolver_for(scene),
                                          options={'journal_dir': folder})
            self.assertEqual(report.applied, [row.id])
            self.assertTrue(scene.list_type('ikHandle'))
            self.assertEqual(scene.list_type('ikEffector'),
                             [SKELETON + '|base_jnt|effector1'])
            result = journal.revert(scene, report.journal_path)
            self.assertEqual(result['failed'], [])
            self.assertEqual(scene.snapshot(), before)

    def test_end_joint_outside_the_start_chain_is_blocked(self):
        scene = build_scene()
        row = self._row('base_jnt|upper_jnt', 'base_jnt')
        layer = Layer(id='L', tab=3, scope='skeleton', rows=[row])
        statuses = apply_mod.resolve_statuses(scene, [layer], resolver_for(scene))
        self.assertEqual(statuses[row.id]['status'], BLOCKED)
        self.assertIn('not under the start joint', statuses[row.id]['reason'])


class SkipPartialRowTests(unittest.TestCase):
    """Skipping a row must still leave the scene revertible.

    With `on_error='skip'` as the default, a row can fail after it has already
    created nodes. Those nodes stay in the scene, so the journal has to cover
    them and Revert has to remove every one.
    """

    def _row(self):
        return Row(id='transform:skeleton:grp|child', kind='transform',
                   ref=Ref(root='skeleton', name='child', type='transform',
                           rel='grp|child'),
                   structure={'parent_ref': {'root': 'skeleton', 'name': 'grp',
                                             'type': 'transform', 'rel': 'grp'},
                              'user_attrs': [{'name': 'tag', 'type': 'string',
                                              'value': 'x'}]})

    def test_row_that_fails_after_creating_nodes_is_fully_reverted(self):
        scene = build_scene()
        before = scene.snapshot()

        class Exploding(FakeScene):
            def add_attr(self, node, spec):
                raise RuntimeError('simulated failure after create')

        exploding = Exploding()
        exploding.nodes = scene.nodes
        exploding.links = scene.links
        row = self._row()
        layer = Layer(id='P', scope='skeleton', rows=[row])
        with tempfile.TemporaryDirectory() as folder:
            report = apply_mod.apply_rows(exploding, [layer], resolver_for(exploding),
                                          options={'journal_dir': folder,
                                                   'create_parents': True})
            self.assertEqual(report.applied, [])
            self.assertEqual(report.skipped[0]['status'], BLOCKED)
            self.assertIn('apply failed', report.skipped[0]['reason'])
            # The row is half applied on purpose: nothing is rolled back.
            self.assertTrue(exploding.exists(SKELETON + '|grp|child'))
            result = journal.revert(exploding, report.journal_path)
            self.assertEqual(result['failed'], [])
            self.assertEqual(exploding.snapshot(), before)


class ReloadToolTests(unittest.TestCase):
    """Maya has to be able to pick up an edited package for certain.

    importlib.reload left the previous module objects in place, so a run could
    report the same failure as before the fix while the file on disk was
    already corrected.
    """

    def test_banner_names_the_version_and_the_folder(self):
        import rig_layers
        self.assertIn(rig_layers.__version__, rig_layers.banner())
        self.assertIn('rig_layers', rig_layers.banner())

    def test_reload_tool_imports_the_current_source(self):
        import subprocess
        code = (
            'import sys, inspect; sys.path.insert(0, {!r}); import rig_layers; '
            'first = rig_layers.banner(); second = rig_layers.reload_tool(); '
            'from rig_layers.core.scene import MayaScene; '
            'print(first == second, '
            "'created' in inspect.signature(MayaScene.ik_handle).parameters)"
        ).format(ROOT)
        out = subprocess.check_output([sys.executable, '-c', code], text=True)
        self.assertIn('True True', out)

    def test_source_stamp_sees_the_package_sources(self):
        import rig_layers
        package = os.path.dirname(os.path.abspath(rig_layers.__file__))
        newest = 0.0
        for folder, _dirs, names in os.walk(package):
            for name in names:
                if name.endswith('.py'):
                    newest = max(newest, os.path.getmtime(os.path.join(folder, name)))
        self.assertGreater(newest, 0.0)
        self.assertEqual(rig_layers.source_stamp(), newest)

    def test_ensure_fresh_keeps_the_loaded_code_when_nothing_changed(self):
        import subprocess
        code = ('import sys; sys.path.insert(0, {!r}); import rig_layers; '
                'original = sys.modules["rig_layers"]; '
                'rig_layers.ensure_fresh(); '
                'print(sys.modules["rig_layers"] is original)').format(ROOT)
        out = subprocess.check_output([sys.executable, '-c', code], text=True)
        self.assertIn('True', out)

    def test_ensure_fresh_reloads_when_a_source_is_newer(self):
        import subprocess
        code = ('import sys; sys.path.insert(0, {!r}); import rig_layers; '
                'original = sys.modules["rig_layers"]; '
                'rig_layers._IMPORTED_AT = 0.0; '
                'rig_layers.ensure_fresh(); '
                'print(sys.modules["rig_layers"] is not original)').format(ROOT)
        out = subprocess.check_output([sys.executable, '-c', code], text=True)
        self.assertIn('True', out)

    def test_shelf_button_goes_through_launch(self):
        from rig_layers.shelf import install_shelf
        command = install_shelf.command_string()
        self.assertIn('rig_layers.launch()', command)
        self.assertNotIn('dialog.show()', command)


class CaptureKindsRecordTests(unittest.TestCase):
    """A layer records the kinds it asked for, so an older file is recognisable.

    A folder written before the utility kind existed applied without a word and
    left 307 of 521 nodes in the wrong place.
    """

    def capture(self):
        scene = build_scene()
        return capture_mod.capture_paths(
            scene, resolver_for(scene), [SKELETON], ('joint', 'transform'),
            'L01', 1, 'skeleton', name_policy={'suffixes': {}}, profile={},
            include_descendants=True)

    def test_capture_records_the_requested_kinds(self):
        self.assertEqual(self.capture().kinds_requested, ['joint', 'transform'])

    def test_the_record_survives_a_file_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            path = store.write_layer(folder, self.capture())
            self.assertEqual(store.read_layer(path).kinds_requested,
                             ['joint', 'transform'])

    def test_a_file_without_the_record_reads_back_empty(self):
        data = self.capture().to_dict()
        data.pop('kinds_requested', None)
        self.assertEqual(Layer.from_dict(data).kinds_requested, [])

class _StubCmds:
    """Just enough of maya.cmds for install() to walk a shelf."""

    def __init__(self, buttons=None, edit_error=None):
        self.buttons = dict(buttons or {})
        self.children = list(self.buttons)
        self.edit_error = edit_error
        self.deleted = []
        self.created = 0

    def shelfLayout(self, name, **flags):
        if flags.get('exists'):
            return True
        if flags.get('query'):
            if flags.get('fullPathName'):
                return 'ShelfTop|' + name
            if flags.get('childArray'):
                return list(self.children)
            if flags.get('style'):
                return 'iconOnly'
            if flags.get('cellWidth'):
                return 36
            if flags.get('cellHeight'):
                return 36
        return None

    def shelfButton(self, name=None, **flags):
        if flags.get('query'):
            return self.buttons.get(name, {}).get('label', '')
        if flags.get('edit'):
            if self.edit_error:
                raise RuntimeError('edit refused')
            self.buttons[name].update(flags)
            return name
        self.created += 1
        new = 'rigLayersButton{0}'.format(self.created)
        self.buttons[new] = dict(flags)
        self.children.append(new)
        return new

    def deleteUI(self, name):
        self.deleted.append(name)
        self.buttons.pop(name, None)
        if name in self.children:
            self.children.remove(name)

    def tabLayout(self, top, **flags):
        return top if flags.get('edit') else []


class _StubMel:
    """Records the MEL install() sends; answers the shelf top level query."""

    def __init__(self):
        self.evaluated = []

    def eval(self, script):
        self.evaluated.append(script)
        return 'ShelfTop' if '$tmp' in script else ''


class ShelfInstallTests(unittest.TestCase):
    """A shelf that already holds the button has to pick up the new command.

    install() left an existing button untouched, so a shelf written before
    launch() existed kept calling dialog.show() and applied whatever Maya had
    cached from that session. Reinstalling changed nothing.
    """

    OLD_COMMAND = 'from rig_layers.ui import dialog; dialog.show()'

    def install_with(self, cmds_stub):
        import types
        from rig_layers.shelf import install_shelf
        maya = types.ModuleType('maya')
        maya.cmds = cmds_stub
        maya.mel = _StubMel()
        keys = ('maya', 'maya.cmds', 'maya.mel')
        saved = {key: sys.modules.get(key) for key in keys}
        sys.modules.update({'maya': maya, 'maya.cmds': maya.cmds, 'maya.mel': maya.mel})
        try:
            return install_shelf.install(verbose=False)
        finally:
            for key, module in saved.items():
                if module is None:
                    sys.modules.pop(key, None)
                else:
                    sys.modules[key] = module

    def existing_shelf(self, edit_error=None):
        return _StubCmds(buttons={'old_button': {'label': 'RigLayers',
                                                   'command': self.OLD_COMMAND}},
                          edit_error=edit_error)

    def test_an_existing_button_keeps_its_place_and_gets_the_new_command(self):
        stub = self.existing_shelf()
        button = self.install_with(stub)
        self.assertEqual(button, 'old_button')
        self.assertEqual(stub.deleted, [])
        self.assertIn('rig_layers.launch()', stub.buttons['old_button']['command'])
        self.assertNotIn('dialog.show()', stub.buttons['old_button']['command'])

    def test_a_button_that_refuses_the_edit_is_replaced(self):
        stub = self.existing_shelf(edit_error='locked')
        button = self.install_with(stub)
        self.assertEqual(stub.deleted, ['old_button'])
        self.assertNotEqual(button, 'old_button')
        self.assertIn('rig_layers.launch()', stub.buttons[button]['command'])
        self.assertEqual(stub.buttons[button]['label'], 'RigLayers')

    def test_an_empty_shelf_gets_a_button_with_the_new_command(self):
        stub = _StubCmds()
        button = self.install_with(stub)
        self.assertEqual(stub.deleted, [])
        self.assertIn('rig_layers.launch()', stub.buttons[button]['command'])

class MeshGeometryTests(unittest.TestCase):
    """A mesh row carries its shapes, so the geometry comes back with it.

    The mesh kind used to store nothing but the transform, which left every
    aux mesh shape behind on a restore.
    """

    BOX = {
        'name': 'boxShape1',
        'points': [[-1.0, -1.0, -1.0], [1.0, -1.0, -1.0], [1.0, 1.0, -1.0],
                   [-1.0, 1.0, -1.0], [-1.0, -1.0, 1.0], [1.0, -1.0, 1.0],
                   [1.0, 1.0, 1.0], [-1.0, 1.0, 1.0]],
        'counts': [4, 4, 4, 4, 4, 4],
        'connects': [0, 1, 2, 3, 4, 5, 6, 7, 0, 1, 5, 4,
                     1, 2, 6, 5, 2, 3, 7, 6, 3, 0, 4, 7],
        'uv_sets': [{'name': 'map1', 'u': [0.0, 1.0], 'v': [0.0, 1.0],
                     'counts': [4], 'ids': [0, 1, 0, 1]}],
        'normals': [[0.0, 0.0, -1.0]] * 24,
        'locked_vertices': [0, 1, 2, 3],
        'shading': 'initialShadingGroup',
        'display': {'overrideEnabled': 0},
    }
    BOX_PATH = SYSTEM + '|box_grp'

    def scene_with_box(self) -> FakeScene:
        scene = build_scene()
        scene.add(self.BOX_PATH, 'transform', SYSTEM,
                  shapes=[dict(self.BOX, type='mesh')])
        scene.add(self.BOX_PATH + '|boxShape1', 'mesh', self.BOX_PATH)
        return scene

    def capture_box(self):
        scene = self.scene_with_box()
        layer = capture_mod.capture_paths(
            scene, resolver_for(scene), [self.BOX_PATH], ('mesh',), 'M01', 4,
            'system', name_policy={'suffixes': {}}, profile={},
            include_descendants=False)
        return scene, layer

    def test_capture_stores_the_shapes_with_their_geometry(self):
        _scene, layer = self.capture_box()
        self.assertTrue(layer.rows, layer.note)
        row = layer.rows[0]
        self.assertEqual(row.kind, 'mesh')
        shapes = row.structure['shapes']
        self.assertEqual(len(shapes), 1)
        self.assertEqual(shapes[0]['name'], 'boxShape1')
        self.assertEqual(shapes[0]['points'], self.BOX['points'])
        self.assertEqual(shapes[0]['connects'], self.BOX['connects'])
        self.assertEqual(shapes[0]['uv_sets'], self.BOX['uv_sets'])
        self.assertEqual(shapes[0]['locked_vertices'], [0, 1, 2, 3])
        self.assertEqual(shapes[0]['shading'], 'initialShadingGroup')

    def test_apply_recreates_the_shapes_and_revert_removes_them(self):
        _source, layer = self.capture_box()
        target = empty_scene()
        before = target.snapshot()
        with tempfile.TemporaryDirectory() as folder:
            report = apply_mod.apply_rows(target, [layer], resolver_for(target),
                                          options={'journal_dir': folder})
            self.assertEqual(report.skipped, [])
            self.assertTrue(target.exists(self.BOX_PATH + '|boxShape1'))
            restored = target.mesh_shapes(self.BOX_PATH)
            self.assertEqual(len(restored), 1)
            self.assertEqual(restored[0]['points'], self.BOX['points'])
            result = journal.revert(target, report.journal_path)
            self.assertEqual(result['failed'], [])
            self.assertEqual(target.snapshot(), before)

    def test_an_existing_shape_is_not_duplicated(self):
        source = self.scene_with_box()
        layer = capture_mod.capture_paths(
            source, resolver_for(source), [self.BOX_PATH], ('mesh',), 'M01', 4,
            'system', name_policy={'suffixes': {}}, profile={},
            include_descendants=False)
        with tempfile.TemporaryDirectory() as folder:
            report = apply_mod.apply_rows(source, [layer], resolver_for(source),
                                          options={'journal_dir': folder})
            self.assertEqual(report.skipped, [])
            self.assertEqual(len(source.mesh_shapes(self.BOX_PATH)), 1)

    def test_a_file_without_shapes_reports_a_note(self):
        row = Row(id='mesh:system:box_grp', kind='mesh',
                  ref=Ref(root='system', name='box_grp', type='transform',
                          rel='box_grp'),
                  structure={'locks': {}, 'user_attrs': [],
                             'geometry': 'excluded'})
        layer = Layer(id='M', tab=4, scope='system', rows=[row])
        target = empty_scene()
        with tempfile.TemporaryDirectory() as folder:
            report = apply_mod.apply_rows(target, [layer], resolver_for(target),
                                          options={'journal_dir': folder})
            self.assertEqual(report.skipped, [])
            self.assertTrue(target.exists(self.BOX_PATH))
            self.assertTrue(any('without its mesh shapes' in note
                                for note in report.notes), report.notes)


class ChannelsTests(unittest.TestCase):
    """Channel state: transform limits, locks, visibility, rotate order.

    The channel state is a layer of its own so it can be applied after every
    pose row. Locks are only ever added, which is what makes a second Apply
    report the node rows it locked as blocked.
    """

    LIMIT_PARENTS = ('minTransLimit', 'maxTransLimit', 'minRotLimit', 'maxRotLimit',
                     'minScaleLimit', 'maxScaleLimit')
    LIMIT_ENABLE_PARENTS = ('minTransLimitEnable', 'maxTransLimitEnable',
                           'minRotLimitEnable', 'maxRotLimitEnable',
                           'minScaleLimitEnable', 'maxScaleLimitEnable')
    JOINT = SKELETON + '|base_jnt'
    UPPER = SKELETON + '|base_jnt|upper_jnt'

    def _with_channel_attrs(self, scene, path, node_type='joint'):
        """Give one node the limit and switch attributes Maya really has."""
        node = scene.nodes[path]
        for parent in self.LIMIT_PARENTS:
            for axis in 'XYZ':
                name = parent.replace('Limit', axis + 'Limit')
                node['attrs'][name] = 0.0 if parent.startswith('min') else 1.0
                node['types'][name] = 'double'
        for parent in self.LIMIT_ENABLE_PARENTS:
            for axis in 'XYZ':
                name = parent.replace('LimitEnable', axis + 'LimitEnable')
                node['attrs'][name] = False
                node['types'][name] = 'bool'
        node['attrs']['inheritsTransform'] = True
        node['types']['inheritsTransform'] = 'bool'
        if node_type == 'joint':
            node['attrs']['segmentScaleCompensate'] = True
            node['types']['segmentScaleCompensate'] = 'bool'
        return path

    def _source(self):
        scene = build_scene()
        self._with_channel_attrs(scene, self.JOINT)
        self._with_channel_attrs(scene, self.UPPER)
        scene.set_attr(self.JOINT + '.minTransXLimit', -3.0)
        scene.set_attr(self.JOINT + '.minTransXLimitEnable', True)
        scene.set_attr(self.JOINT + '.rotateOrder', 2)
        scene.set_attr(self.JOINT + '.visibility', False)
        scene.set_attr(self.JOINT + '.segmentScaleCompensate', False)
        scene.set_attr(self.JOINT + '.rotateX', 45.0)
        scene.set_attr(self.JOINT + '.jointOrient', [10.0, 20.0, 30.0])
        scene.set_locked(self.JOINT + '.translateX', True)
        scene.set_locked(self.JOINT + '.scale', True)
        return scene

    def _target(self):
        scene = build_scene()
        self._with_channel_attrs(scene, self.JOINT)
        self._with_channel_attrs(scene, self.UPPER)
        # A different state from the source, so every write is visible.
        scene.set_attr(self.JOINT + '.minTransXLimit', 0.0)
        scene.set_attr(self.JOINT + '.minTransXLimitEnable', False)
        scene.set_attr(self.JOINT + '.rotateOrder', 0)
        scene.set_attr(self.JOINT + '.visibility', True)
        scene.set_attr(self.JOINT + '.segmentScaleCompensate', True)
        scene.set_attr(self.JOINT + '.rotateX', 0.0)
        scene.set_attr(self.JOINT + '.jointOrient', [0.0, 0.0, 0.0])
        return scene

    def _capture(self, scene, layer_id='S4_skeleton_channels'):
        return capture_mod.capture_paths(
            scene, resolver_for(scene), [SKELETON], ('channels',), layer_id, 4,
            'skeleton', name_policy={'suffixes': {}}, profile={},
            include_descendants=True)

    def _apply(self, scene, layers, folder):
        return apply_mod.apply_rows(scene, layers, resolver_for(scene),
                                    options={'journal_dir': folder})

    def test_capture_records_limits_switches_order_and_locks(self):
        layer = self._capture(self._source())
        row = layer.row_by_id('channels:skeleton:base_jnt')
        self.assertIsNotNone(row)
        structure = row.structure
        self.assertEqual(structure['node_kind'], 'joint')
        self.assertEqual(structure['rotate_order'], 2)
        self.assertFalse(structure['visibility'])
        self.assertFalse(structure['segment_scale_compensate'])
        self.assertTrue(structure['inherits_transform'])
        self.assertEqual(sorted(structure['limits']),
                         sorted(self.LIMIT_PARENTS + self.LIMIT_ENABLE_PARENTS))
        self.assertEqual(structure['limits']['minTransLimit'][0], -3.0)
        self.assertEqual(structure['limits']['minTransLimitEnable'],
                         [True, False, False])
        self.assertEqual(structure['locks'], {'translateX': True, 'scale': True})

    def test_capture_does_not_touch_the_scene(self):
        scene = self._source()
        before = scene.snapshot()
        self._capture(scene)
        self.assertEqual(scene.snapshot(), before)

    def test_apply_writes_the_range_before_the_enable(self):
        layer = self._capture(self._source())
        target = self._target()
        with tempfile.TemporaryDirectory() as folder:
            report = self._apply(target, [layer], folder)
            self.assertEqual(report.skipped, [])
        self.assertEqual(target.get_attr(self.JOINT + '.minTransXLimit'), -3.0)
        self.assertTrue(target.get_attr(self.JOINT + '.minTransXLimitEnable'))
        writes = [line for line in target.log
                  if line.startswith('attr ' + self.JOINT + '.minTransXLimit')]
        self.assertLess(
            writes.index('attr ' + self.JOINT + '.minTransXLimit = -3.0'),
            writes.index('attr ' + self.JOINT + '.minTransXLimitEnable = True'))

    def test_apply_never_unlocks_a_plug_the_layer_did_not_lock(self):
        layer = self._capture(self._source())
        target = self._target()
        target.set_locked(self.JOINT + '.rotateY', True)
        with tempfile.TemporaryDirectory() as folder:
            report = self._apply(target, [layer], folder)
            ops = journal.Journal.load(report.journal_path).ops
        self.assertTrue(target.is_locked(self.JOINT + '.translateX'))
        self.assertTrue(target.is_locked(self.JOINT + '.scale'))
        # Already locked by the scene and not in the layer: it stays locked.
        self.assertTrue(target.is_locked(self.JOINT + '.rotateY'))
        self.assertNotIn(self.JOINT + '.rotateY', [op.get('plug') for op in ops])

    def test_pose_off_skips_the_values_but_still_locks(self):
        layer = self._capture(self._source())
        for row in layer.rows:
            row.pose = False
        target = self._target()
        with tempfile.TemporaryDirectory() as folder:
            self._apply(target, [layer], folder)
        self.assertEqual(target.get_attr(self.JOINT + '.minTransXLimit'), 0.0)
        self.assertEqual(target.get_attr(self.JOINT + '.rotateOrder'), 0)
        self.assertTrue(target.is_locked(self.JOINT + '.translateX'))
        self.assertTrue(target.is_locked(self.JOINT + '.scale'))

    def test_rotate_order_is_written_and_the_rotation_written_back(self):
        layer = self._capture(self._source())
        target = self._target()
        target.set_attr(self.JOINT + '.rotate', [1.0, 2.0, 3.0])
        target.set_attr(self.JOINT + '.rotateX', 1.0)
        target.set_attr(self.JOINT + '.rotateY', 2.0)
        target.set_attr(self.JOINT + '.rotateZ', 3.0)
        target.set_attr(self.JOINT + '.jointOrient', [4.0, 5.0, 6.0])
        with tempfile.TemporaryDirectory() as folder:
            report = self._apply(target, [layer], folder)
            plugs = [op.get('plug')
                     for op in journal.Journal.load(report.journal_path).ops]
        self.assertEqual(target.get_attr(self.JOINT + '.rotateOrder'), 2)
        self.assertEqual(target.get_attr(self.JOINT + '.rotate'), [1.0, 2.0, 3.0])
        self.assertEqual(target.get_attr(self.JOINT + '.jointOrient'), [4.0, 5.0, 6.0])
        self.assertTrue(any('written back' in note for note in report.notes),
                        report.notes)
        self.assertIn(self.JOINT + '.rotateOrder', plugs)
        self.assertNotIn(self.JOINT + '.rotate', plugs)
        self.assertNotIn(self.JOINT + '.jointOrient', plugs)

    def test_revert_unlocks_only_what_the_tool_locked(self):
        layer = self._capture(self._source())
        target = self._target()
        target.set_locked(self.JOINT + '.rotateY', True)
        with tempfile.TemporaryDirectory() as folder:
            report = self._apply(target, [layer], folder)
            result = journal.revert(target, report.journal_path)
        self.assertEqual(result['failed'], [])
        self.assertFalse(target.is_locked(self.JOINT + '.translateX'))
        self.assertFalse(target.is_locked(self.JOINT + '.scale'))
        self.assertTrue(target.is_locked(self.JOINT + '.rotateY'))
        self.assertEqual(target.get_attr(self.JOINT + '.rotateOrder'), 0)
        self.assertEqual(target.get_attr(self.JOINT + '.minTransXLimit'), 0.0)
        self.assertFalse(target.get_attr(self.JOINT + '.minTransXLimitEnable'))

    def test_a_driven_or_locked_plug_is_skipped_with_a_note(self):
        layer = self._capture(self._source())
        target = self._target()
        target.add(SYSTEM + '|driver_grp', 'transform', SYSTEM,
                   attrs={'translateX': 1.0}, types={'translateX': 'double'})
        target.connect(SYSTEM + '|driver_grp.translateX',
                       self.JOINT + '.minTransXLimit')
        target.set_locked(self.JOINT + '.minTransYLimit', True)
        with tempfile.TemporaryDirectory() as folder:
            report = self._apply(target, [layer], folder)
        # The row still lands: one unwritable plug does not block the rest.
        self.assertEqual(report.skipped, [])
        self.assertTrue(target.is_locked(self.JOINT + '.translateX'))
        self.assertTrue(any('is driven' in note for note in report.notes),
                        report.notes)
        self.assertTrue(any('is locked' in note for note in report.notes),
                        report.notes)

    def test_a_state_layer_is_never_the_layer_a_node_waits_for(self):
        source = self._source()
        node_layer = capture_skeleton(source)
        state_layer = self._capture(source)
        # A connection row points at a node the state layer also reads.
        node_layer.rows.append(Row(
            id='connection:driver->base', kind='connection',
            structure={'source': {'ref': Ref(root='system', name='handle_grp',
                                            type='transform',
                                            rel='handle_grp').to_dict(),
                                  'attr': 'translateX'},
                       'destination': {'ref': Ref(root='skeleton', name='base_jnt',
                                                  type='joint',
                                                  rel='base_jnt').to_dict(),
                                       'attr': 'translateX'}}))
        deps = apply_mod.layer_dependencies([node_layer, state_layer])
        self.assertNotIn(state_layer.id, deps[node_layer.id])
        order = [layer.id for layer in
                 apply_mod.order_layers([node_layer, state_layer])]
        self.assertLess(order.index(node_layer.id), order.index(state_layer.id))

    def test_the_state_rows_land_after_every_row_that_writes_a_node(self):
        source = self._source()
        node_layer = capture_skeleton(source)
        state_layer = self._capture(source)
        plan = apply_mod.order_run([node_layer, state_layer])
        positions = {row.id: index for index, (_layer, row) in enumerate(plan)}
        node_ids = [row.id for row in node_layer.rows]
        state_ids = [row.id for row in state_layer.rows]
        self.assertTrue(node_ids and state_ids)
        # A state row has no parent to wait for, so without an explicit rule it
        # slips ahead of a node row that is still waiting for its own parent.
        self.assertLess(max(positions[item] for item in node_ids),
                        min(positions[item] for item in state_ids))

    def test_a_state_layer_is_not_reported_as_the_owner_of_a_node(self):
        source = self._source()
        node_layer = capture_skeleton(source)
        state_layer = self._capture(source)
        outside = apply_mod.external_refs([node_layer, state_layer], [node_layer])
        self.assertEqual(outside.get(node_layer.id, {}), {})

    def test_a_parent_and_its_child_in_one_selection_give_one_row_each(self):
        scene = self._source()
        layer = capture_mod.capture_paths(
            scene, resolver_for(scene), [SKELETON, self.JOINT], ('channels',),
            'S4_skeleton_channels', 4, 'skeleton', name_policy={'suffixes': {}},
            profile={}, include_descendants=True)
        ids = [row.id for row in layer.rows]
        self.assertEqual(len(ids), len(set(ids)))
        validate_layer(layer)

    def test_the_layer_file_round_trips(self):
        layer = self._capture(self._source())
        again = layer_from_dict(layer_to_dict(layer))
        self.assertEqual([row.id for row in again.rows], [row.id for row in layer.rows])
        self.assertEqual(again.rows[0].structure, layer.rows[0].structure)

    def test_a_second_apply_reports_the_rows_the_locks_now_block(self):
        """Locks are never released, so a second run reports what it blocked.

        This is the cost of "lock only, never unlock": the channel state has to
        be applied last, and once it lands the node rows it locked come back as
        blocked on the next run.
        """
        source = self._source()
        node_layer = capture_skeleton(source)
        state_layer = self._capture(source)
        target = build_scene()
        for path in (self.JOINT, self.UPPER):
            self._with_channel_attrs(target, path)
        with tempfile.TemporaryDirectory() as folder:
            first = self._apply(target, [node_layer, state_layer], folder)
            self.assertEqual(first.skipped, [])
            second = self._apply(target, [node_layer, state_layer], folder)
        blocked = {item['id'] for item in second.skipped}
        self.assertIn('joint:skeleton:base_jnt', blocked)

    def test_a_scalar_is_never_written_with_a_type_flag(self):
        with maya_scene_stub() as (scene, cmds):
            scene.set_attr('|a.translateX', 1.0, type='doubleLinear')
            scene.set_attr('|a.visibility', False, type='bool')
            scene.set_attr('|a.rotateOrder', 2, type='enum')
            scene.set_attr('|a.translate', [1.0, 2.0, 3.0], type='double3')
        calls = [call for call in cmds.calls if call[0] == 'setAttr']
        self.assertEqual(len(calls), 4)
        self.assertNotIn('type', calls[0][2])
        self.assertNotIn('type', calls[1][2])
        self.assertNotIn('type', calls[2][2])
        self.assertEqual(calls[3][2]['type'], 'double3')


class ConstraintLayerTests(unittest.TestCase):
    """Constraints are their own layer and land after the IK handles."""

    def test_the_constraint_layer_is_the_tab_five_layer(self):
        # Constraints are a layer of their own now, not an extra layer beside
        # the IK handles, so they use the tab 5 id.
        self.assertEqual(registration.selection_layer_id(5, 'arm'), 'S5_arm')
        self.assertGreater(registration.selection_layer_id(5, 'arm'),
                           registration.selection_layer_id(4, 'arm'))

    def test_the_constraint_kind_belongs_to_tab_five(self):
        self.assertEqual(tab_for_kinds(('constraint',)), 5)

    def test_a_constraint_creates_its_node(self):
        # A constraint builds its node, so it has to stay in the dependency
        # index. Only the channel state creates nothing.
        self.assertNotIn('constraint', STATE_ONLY_KINDS)
        self.assertIn('channels', STATE_ONLY_KINDS)

    def _handle_layer(self):
        return Layer(id='S3_rig', tab=3, scope='rig', rows=[
            Row(id='ik_handle:rig:h1', kind='ik_handle',
                ref=Ref(root='rig', name='h1', type='ikHandle', rel='h1'),
                structure={'solver': 'ikRPsolver',
                           'start': Ref(root='rig', name='base_jnt', type='joint',
                                        rel='base_jnt').to_dict(),
                           'end': Ref(root='rig', name='upper_jnt', type='joint',
                                      rel='base_jnt|upper_jnt').to_dict(),
                           'parent': None, 'attrs': {}})])

    def _constraint_layer(self):
        # The destination is a joint the handle row also names, so the two
        # layers point at each other and the order cannot come from the edges.
        return Layer(id='S3_rig_constraints', tab=3, scope='rig',
                     requires=['S3_rig'],
                     rows=[Row(id='constraint:rig:c1', kind='constraint',
                               ref=Ref(root='rig', name='c1',
                                       type='parentConstraint', rel='c1'),
                               structure={'type': 'parentConstraint', 'name': 'c1',
                                          'destination': Ref(
                                              root='rig', name='base_jnt',
                                              type='joint',
                                              rel='base_jnt').to_dict(),
                                          'parent': None,
                                          'targets': [{'ref': Ref(
                                              root='rig', name='handle_grp',
                                              type='transform',
                                              rel='handle_grp').to_dict(),
                                              'weight': 1.0}],
                                          'axes': {}, 'outputs': [], 'settings': {},
                                          'offset_policy': 'stored'})])

    def test_a_constraint_layer_lands_after_the_handle_layer(self):
        handle_layer = self._handle_layer()
        constraint_layer = self._constraint_layer()
        deps = apply_mod.layer_dependencies([constraint_layer, handle_layer])
        # The requirement is the only edge: the handle rows name the joints,
        # not the constraint node, so nothing points back.
        self.assertIn(handle_layer.id, deps[constraint_layer.id])
        self.assertNotIn(constraint_layer.id, deps[handle_layer.id])
        order = [layer.id for layer in
                 apply_mod.order_layers([constraint_layer, handle_layer])]
        self.assertLess(order.index(handle_layer.id), order.index(constraint_layer.id))

    def test_a_cycle_between_the_two_layers_is_reported_by_the_plan(self):
        handle_layer = self._handle_layer()
        constraint_layer = self._constraint_layer()
        # A handle row that names the constraint node makes the two layers need
        # each other. Neither can be built first, so the tool does not invent
        # an order: the plan says the order between them is not forced.
        handle_layer.rows[0].structure['curve'] = Ref(
            root='rig', name='c1', type='parentConstraint', rel='c1').to_dict()
        steps = apply_mod.plan_steps([constraint_layer, handle_layer])
        by_id = {step['id']: step for step in steps}
        self.assertEqual(by_id[constraint_layer.id]['cycle'], [handle_layer.id])
        self.assertEqual(by_id[handle_layer.id]['cycle'], [constraint_layer.id])

    def test_every_constraint_row_comes_after_every_handle_row(self):
        handle_layer = self._handle_layer()
        constraint_layer = self._constraint_layer()
        plan = apply_mod.order_run([constraint_layer, handle_layer])
        ids = [row.id for _layer, row in plan]
        self.assertLess(ids.index('ik_handle:rig:h1'), ids.index('constraint:rig:c1'))

    def test_a_constraint_only_layer_is_still_ordered_when_it_requires_nothing(self):
        handle_layer = self._handle_layer()
        constraint_layer = self._constraint_layer()
        constraint_layer.requires = []
        order = [layer.id for layer in
                 apply_mod.order_layers([constraint_layer, handle_layer])]
        self.assertLess(order.index(handle_layer.id), order.index(constraint_layer.id))

    def test_a_node_layer_is_not_pushed_back(self):
        node_layer = capture_skeleton(build_scene())
        constraint_layer = self._constraint_layer()
        order = [layer.id for layer in
                 apply_mod.order_layers([constraint_layer, node_layer])]
        self.assertLess(order.index(node_layer.id), order.index(constraint_layer.id))


class ConstraintReleaseJournalTests(unittest.TestCase):
    """A release is journalled as disconnect and attr ops, and reverts exactly."""

    NODE = SYSTEM + '|handle_grp|pc1'
    WEIGHT = NODE + '.handle_grp_w0'
    OUTPUT = NODE + '.constraintTranslateX'
    DESTINATION = SKELETON + '|base_jnt.translateX'
    DRIVER = RIG + '|switch_ctl.ik_fk'

    def _scene(self):
        scene = build_scene()
        scene.add(RIG + '|switch_ctl', 'transform', RIG,
                  attrs={'ik_fk': 1.0}, types={'ik_fk': 'double'})
        scene.add(self.NODE, 'pointConstraint', SYSTEM + '|handle_grp',
                  attrs={'handle_grp_w0': 1.0}, types={'handle_grp_w0': 'double'},
                  extra={'targets': [SYSTEM + '|handle_grp'],
                         'destination': SKELETON + '|base_jnt',
                         'axes': {}, 'settings': {}, 'aliases': ['handle_grp_w0'],
                         'indices': [0]})
        scene.connect(self.OUTPUT, self.DESTINATION)
        return scene

    def _zero_release(self, scene, folder):
        """What Release (zero) writes for a weight another node drives."""
        record = journal.Journal.start(folder, 'release_constraints',
                                       {'kind': 'release_constraints', 'mode': 'zero'})
        record.record({'op': journal.OP_DISCONNECT, 'source': self.DRIVER,
                       'destination': self.WEIGHT})
        scene.disconnect(self.DRIVER, self.WEIGHT)
        record.record({'op': journal.OP_ATTR, 'plug': self.WEIGHT,
                       'before': 1.0, 'after': 0.0})
        scene.set_attr(self.WEIGHT, 0.0)
        record.close()
        return record.path

    def _disconnect_release(self, scene, folder):
        """What Release (disconnect) writes for one constraint output."""
        record = journal.Journal.start(folder, 'release_constraints',
                                       {'kind': 'release_constraints',
                                        'mode': 'disconnect'})
        record.record({'op': journal.OP_DISCONNECT, 'source': self.OUTPUT,
                       'destination': self.DESTINATION})
        scene.disconnect(self.OUTPUT, self.DESTINATION)
        record.close()
        return record.path

    def test_a_zero_release_is_restored_value_first_then_the_link(self):
        scene = self._scene()
        scene.connect(self.DRIVER, self.WEIGHT)
        with tempfile.TemporaryDirectory() as folder:
            path = self._zero_release(scene, folder)
            self.assertEqual(journal.verify(scene, journal.Journal.load(path)), [])
            result = journal.revert(scene, path)
        self.assertEqual(result['failed'], [])
        self.assertEqual(scene.get_attr(self.WEIGHT), 1.0)
        self.assertEqual(scene.src_of(self.WEIGHT), self.DRIVER)
        self.assertTrue(scene.exists(self.NODE))
        # The value has to be writable when it is put back, so the reconnect
        # comes after it: the ops revert in reverse order.
        tail = scene.log[-2:]
        self.assertIn('attr ' + self.WEIGHT, tail[0])
        self.assertIn('connect ' + self.DRIVER, tail[1])

    def test_a_disconnect_release_is_restored_without_touching_the_weight(self):
        scene = self._scene()
        with tempfile.TemporaryDirectory() as folder:
            path = self._disconnect_release(scene, folder)
            self.assertEqual(journal.verify(scene, journal.Journal.load(path)), [])
            result = journal.revert(scene, path)
        self.assertEqual(result['failed'], [])
        self.assertEqual(scene.src_of(self.DESTINATION), self.OUTPUT)
        self.assertEqual(scene.get_attr(self.WEIGHT), 1.0)

    def test_a_weight_changed_by_hand_stops_a_plain_restore(self):
        scene = self._scene()
        scene.connect(self.DRIVER, self.WEIGHT)
        with tempfile.TemporaryDirectory() as folder:
            path = self._zero_release(scene, folder)
            scene.set_attr(self.WEIGHT, 0.5)
            problems = journal.verify(scene, journal.Journal.load(path))
            self.assertTrue(any('attribute changed since apply' in item
                                for item in problems), problems)
            with self.assertRaises(journal.JournalError):
                journal.revert(scene, path)
            forced = journal.revert(scene, path, force=True)
        self.assertTrue(forced['forced'])
        self.assertEqual(scene.get_attr(self.WEIGHT), 1.0)

    def test_an_output_reconnected_by_hand_stops_a_plain_restore(self):
        scene = self._scene()
        with tempfile.TemporaryDirectory() as folder:
            path = self._disconnect_release(scene, folder)
            scene.connect(self.OUTPUT, self.DESTINATION)
            problems = journal.verify(scene, journal.Journal.load(path))
            self.assertTrue(any('connection still present' in item
                                for item in problems), problems)
            with self.assertRaises(journal.JournalError):
                journal.revert(scene, path)

    def test_a_deleted_constraint_is_reported_instead_of_crashing(self):
        scene = self._scene()
        scene.connect(self.DRIVER, self.WEIGHT)
        with tempfile.TemporaryDirectory() as folder:
            path = self._zero_release(scene, folder)
            scene.delete([self.NODE])
            problems = journal.verify(scene, journal.Journal.load(path))
            self.assertTrue(any('attribute is gone' in item for item in problems), problems)
            # Nothing is left to restore, and the restore must not raise.
            result = journal.revert(scene, path, force=True)
        self.assertIsInstance(result['failed'], list)

    def test_a_failed_write_leaves_an_op_restore_has_to_force(self):
        scene = self._scene()
        scene.connect(self.DRIVER, self.WEIGHT)
        with tempfile.TemporaryDirectory() as folder:
            # Recorded before the scene changes, so a write that never lands
            # still leaves an op. Restore has to say so instead of guessing.
            record = journal.Journal.start(folder, 'release_constraints',
                                           {'kind': 'release_constraints',
                                            'mode': 'zero'})
            record.record({'op': journal.OP_ATTR, 'plug': self.WEIGHT,
                           'before': 1.0, 'after': 0.0})
            record.close()
            problems = journal.verify(scene, journal.Journal.load(record.path))
            self.assertTrue(any('attribute changed since apply' in item
                                for item in problems), problems)


def main() -> int:
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    results_dir = os.path.join(ROOT, 'validation', 'results')
    os.makedirs(results_dir, exist_ok=True)
    summary = {'suite': 'rig_layers_offline', 'tests': result.testsRun,
               'failures': len(result.failures), 'errors': len(result.errors),
               'skipped': len(result.skipped),
               'failed_names': [str(case) for case, _ in result.failures + result.errors]}
    with open(os.path.join(results_dir, 'rig_layers_offline.json'), 'w',
              encoding='utf-8') as stream:
        json.dump(summary, stream, ensure_ascii=False, indent=2)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    raise SystemExit(main())
