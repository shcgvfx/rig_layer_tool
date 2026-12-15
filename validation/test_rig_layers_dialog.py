"""Dialog behaviour checks. Offscreen, no scene.

    mayapy.exe validation/test_rig_layers_dialog.py

The real Dialog is built offscreen against synthetic layers, so button wiring,
column layout, the export folder chooser, the plan text and the guard
conditions are proven without a scene and without a human. Maya is never
initialised: the status pass Refresh runs reads a scene that does not exist, and
no test asserts on what it reports.

The offline suites in this folder have to keep working without PySide6, so this
file is deliberately not part of `run.py selftest`.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

# The dialog is built and inspected without a window server. An explicit value
# in the environment wins, so a run can still be pointed at a real display.
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from PySide6 import QtCore, QtWidgets

from rig_layers.core import store
from rig_layers.core.schema import Layer, Manifest, Ref, Row
from rig_layers.core.testing import FakeScene
from rig_layers.ui.dialog import (LAYER_COLUMNS, RELEASE_DISCONNECT, RELEASE_ZERO,
                                      ROW_COLUMNS, TABS, Dialog)

# Synthetic fixtures, not names from any production rig.
RIG = 'rig_root'
SKELETON = RIG + '|skeleton_grp'
SYSTEM = RIG + '|system_grp'
ROOTS = {'skeleton': SKELETON, 'system': SYSTEM}

BUTTONS = (
    'Browse...', 'Add root from selection', 'Remove root', 'Load profile...',
    'Register selection', 'Unregister selection',
    'Export checked', 'Export all', 'Export layer',
    'Import layers...',
    'Preview', 'Apply', 'Apply next step', 'Show plan', 'Revert...',
    'Release (zero)', 'Release (disconnect)', 'Restore constraints',
    'Remove layer', 'Refresh', 'Close',
)
# One plan button covers every tab, and ticking layers in the tree already
# selects what Apply runs, so the per-tab Apply is gone too.
REMOVED_BUTTONS = ('Scan scene', 'Show this tab plan', 'Apply this tab only')

OPTIONS = (
    'Save a scene copy before Apply (needs Maya write access)',
    'Register selection with its children',
    'Create missing boundary parents',
    'Create missing parent groups',
    'Skip rows that fail instead of rolling back',
)


def _row(row_id, kind, root, rel, name, node_type):
    return Row(id=row_id, kind=kind,
               ref=Ref(root=root, name=name, type=node_type, rel=rel),
               structure={'locks': {}},
               values={'translate': [0.0, 0.0, 0.0]},
               source={'tool': 'capture'})


def _layer(layer_id, tab, scope, rows, requires=()):
    return Layer(id=layer_id, tab=tab, scope=scope, requires=list(requires),
                 rows=list(rows), roots={scope: ROOTS[scope]},
                 kinds_requested=sorted({row.kind for row in rows}))


def build_layers():
    """Four layers over two roots. Tabs 4, 5 and 6 are deliberately empty."""
    return [
        _layer('L01', 1, 'skeleton', [
            _row('joint:skeleton:base_jnt', 'joint', 'skeleton', 'base_jnt',
                 'base_jnt', 'joint'),
            _row('joint:skeleton:base_jnt|upper_jnt', 'joint', 'skeleton',
                 'base_jnt|upper_jnt', 'upper_jnt', 'joint'),
        ]),
        _layer('L02', 1, 'system', [
            _row('transform:system:handle_grp', 'transform', 'system',
                 'handle_grp', 'handle_grp', 'transform'),
        ]),
        _layer('L03', 2, 'skeleton', [
            _row('controller:skeleton:base_ctl', 'controller', 'skeleton',
                 'base_ctl', 'base_ctl', 'transform'),
        ], requires=['L01']),
        _layer('L04', 3, 'system', [
            _row('locator:system:guide_loc', 'locator', 'system', 'guide_loc',
                 'guide_loc', 'transform'),
        ]),
    ]


class _Probe:
    """Replace the modal Qt dialogs with recorders.

    The real dialog code runs; nothing waits for a human. Answers are queued
    per kind, so a case that never asks cannot leak its answer into the next.
    """

    KINDS = ('dir', 'files', 'file', 'info', 'warning', 'question', 'item', 'text')

    def __init__(self):
        self.calls = []
        self.answers = {kind: [] for kind in self.KINDS}
        self._saved = []

    def install(self):
        ok = QtWidgets.QMessageBox.StandardButton.Ok
        no = QtWidgets.QMessageBox.StandardButton.No
        self._replace(QtWidgets.QFileDialog, 'getExistingDirectory', 'dir',
                      lambda answer: answer or '')
        self._replace(QtWidgets.QFileDialog, 'getOpenFileNames', 'files',
                      lambda answer: (list(answer or ()), ''))
        self._replace(QtWidgets.QFileDialog, 'getOpenFileName', 'file',
                      lambda answer: (answer or '', ''))
        self._replace(QtWidgets.QMessageBox, 'information', 'info',
                      lambda answer: answer or ok)
        self._replace(QtWidgets.QMessageBox, 'warning', 'warning',
                      lambda answer: answer or ok)
        self._replace(QtWidgets.QMessageBox, 'question', 'question',
                      lambda answer: answer or no)
        self._replace(QtWidgets.QInputDialog, 'getItem', 'item',
                      lambda answer: (answer or '', answer is not None))
        self._replace(QtWidgets.QInputDialog, 'getText', 'text',
                      lambda answer: (answer or '', answer is not None))
        return self

    def _replace(self, owner, name, kind, shape):
        self._saved.append((owner, name, getattr(owner, name, None)))

        def fake(*args, **kwargs):
            # args[0] is the parent widget, which says nothing about the call.
            self.calls.append({'kind': kind, 'args': list(args[1:])})
            queue = self.answers[kind]
            return shape(queue.pop(0) if queue else None)

        setattr(owner, name, staticmethod(fake))

    def restore(self):
        for owner, name, original in reversed(self._saved):
            setattr(owner, name, original)
        self._saved = []

    def kinds(self):
        return [call['kind'] for call in self.calls]

    def of(self, kind):
        return [call for call in self.calls if call['kind'] == kind]


class _DialogCase(unittest.TestCase):
    def setUp(self):
        self.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        self.probe = _Probe().install()
        self.addCleanup(self.probe.restore)
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.folder = os.path.join(self.work.name, 'work')
        os.makedirs(self.folder, exist_ok=True)
        self.dialog = Dialog()
        self.addCleanup(self.dialog.deleteLater)
        self.dialog.workspace.setText(self.folder)
        self.dialog._auto_folder = ''
        for key, path in ROOTS.items():
            self.dialog._insert_root_row(key, path)
        self.layers = build_layers()
        self.dialog.layers = list(self.layers)
        self.dialog.fill_trees()

    def log(self):
        return self.dialog.log.toPlainText()

    def labels(self):
        return sorted(button.text()
                      for button in self.dialog.findChildren(QtWidgets.QPushButton))

    def select(self, tab, index=0):
        tree = self.dialog.trees[tab]
        tree.setCurrentItem(tree.topLevelItem(index))
        return tree.topLevelItem(index)

    def untick_every_layer(self):
        for tab, _title in TABS:
            tree = self.dialog.trees[tab]
            for index in range(tree.topLevelItemCount()):
                tree.topLevelItem(index).setCheckState(
                    0, QtCore.Qt.CheckState.Unchecked)

    def path(self, name):
        return os.path.join(self.work.name, name)

    def target(self, name):
        path = self.path(name)
        os.makedirs(path, exist_ok=True)
        return path

    def written(self, folder):
        return sorted(os.path.basename(item) for item in store.list_layer_files(folder))


class DialogStructureTests(_DialogCase):
    def test_six_tabs_with_their_titles(self):
        titles = [self.dialog.tabs.tabText(index)
                  for index in range(self.dialog.tabs.count())]
        self.assertEqual(titles, [title for _tab, title in TABS])
        self.assertEqual(len(titles), 6)
        self.assertEqual(titles, ['Joint', 'Joint + Controller', 'Locator',
                                  'IK Handler', 'Constraint', 'Driven Key'])

    def test_tree_and_row_columns(self):
        for tab, _title in TABS:
            tree = self.dialog.trees[tab]
            self.assertEqual(tree.columnCount(), len(LAYER_COLUMNS))
            self.assertEqual([tree.headerItem().text(index)
                              for index in range(tree.columnCount())],
                             list(LAYER_COLUMNS))
            table = self.dialog.tables[tab]
            self.assertEqual(table.columnCount(), len(ROW_COLUMNS))
            self.assertEqual([table.horizontalHeaderItem(index).text()
                              for index in range(table.columnCount())],
                             list(ROW_COLUMNS))

    def test_every_expected_button_is_there_and_scan_scene_is_gone(self):
        labels = self.labels()
        for expected in BUTTONS:
            self.assertIn(expected, labels)
        for gone in REMOVED_BUTTONS:
            self.assertNotIn(gone, labels)

    def test_option_checkboxes_and_their_defaults(self):
        labels = [box.text()
                  for box in self.dialog.findChildren(QtWidgets.QCheckBox)]
        for expected in OPTIONS:
            self.assertIn(expected, labels)
        self.assertTrue(self.dialog.include_children.isChecked())
        self.assertTrue(self.dialog.create_boundary.isChecked())
        self.assertTrue(self.dialog.create_parents.isChecked())
        self.assertTrue(self.dialog.skip_errors.isChecked())
        self.assertFalse(self.dialog.backup.isChecked())

    def test_roots_table_columns(self):
        table = self.dialog.roots_table
        self.assertEqual(table.columnCount(), 2)
        self.assertEqual([table.horizontalHeaderItem(index).text() for index in range(2)],
                         ['Root key', 'Scene path'])
        self.assertEqual(self.dialog.roots(), ROOTS)

    def test_the_folder_field_starts_on_the_default_and_is_readable(self):
        self.assertEqual(self.dialog.folder(), self.folder)


class TreeAndRowTests(_DialogCase):
    def test_layers_land_in_their_own_tab(self):
        counts = {tab: self.dialog.trees[tab].topLevelItemCount() for tab, _title in TABS}
        self.assertEqual(counts, {1: 2, 2: 1, 3: 1, 4: 0, 5: 0, 6: 0})

    def test_a_tree_row_shows_the_layer_summary(self):
        item = self.dialog.trees[1].topLevelItem(0)
        self.assertEqual(item.text(1), 'L01')
        self.assertEqual(item.text(2), 'skeleton')
        self.assertEqual(item.text(3), '2')
        self.assertEqual(item.text(4), '')
        self.assertEqual(item.text(5), 'ok')
        self.assertEqual(item.checkState(0), QtCore.Qt.CheckState.Checked)

    def test_a_tree_row_counts_blocked_rows(self):
        self.dialog.statuses = {self.layers[0].rows[0].id: {'status': 'blocked',
                                                            'reason': 'locked'}}
        self.dialog.fill_trees()
        self.assertEqual(self.dialog.trees[1].topLevelItem(0).text(5), '1 blocked')

    def test_the_selected_layer_fills_the_row_table(self):
        self.select(1, 0)
        table = self.dialog.tables[1]
        self.assertEqual(table.rowCount(), 2)
        self.assertEqual(table.item(0, 2).text(), 'joint')
        self.assertEqual(table.item(0, 3).text(), 'base_jnt')
        self.assertEqual(table.item(0, 4).text(), 'joint')
        self.assertEqual(table.item(0, 6).text(), 'pending')

    def test_unticking_use_and_pose_is_written_back_to_the_row(self):
        self.select(1, 0)
        table = self.dialog.tables[1]
        table.item(0, 0).setCheckState(QtCore.Qt.CheckState.Unchecked)
        table.item(0, 1).setCheckState(QtCore.Qt.CheckState.Unchecked)
        self.dialog.sync_table_state(table)
        self.assertFalse(self.layers[0].rows[0].use)
        self.assertFalse(self.layers[0].rows[0].pose)

    def test_the_delete_key_only_takes_a_row_off_the_staged_list(self):
        self.select(1, 0)
        table = self.dialog.tables[1]
        table.selectRow(0)
        self.dialog.exclude_selected(table)
        self.assertFalse(self.layers[0].rows[0].use)
        self.assertIn('excluded 1 row(s) from the staged set; scene unchanged',
                      self.log())
        self.assertIsNone(self.dialog._scene)


class SelectionTests(_DialogCase):
    def test_checked_rows_covers_every_tab(self):
        layers, row_ids = self.dialog.checked_rows()
        self.assertEqual([layer.id for layer in layers], ['L01', 'L02', 'L03', 'L04'])
        self.assertEqual(len(row_ids), 5)

    def test_unticking_a_layer_removes_its_rows(self):
        self.dialog.trees[1].topLevelItem(0).setCheckState(
            0, QtCore.Qt.CheckState.Unchecked)
        layers, row_ids = self.dialog.checked_rows()
        self.assertEqual([layer.id for layer in layers], ['L02', 'L03', 'L04'])
        self.assertEqual(len(row_ids), 3)

    def test_unticking_a_row_removes_only_that_row(self):
        self.select(1, 0)
        self.dialog.tables[1].item(1, 0).setCheckState(
            QtCore.Qt.CheckState.Unchecked)
        self.dialog._sync_all_tables()
        _layers, row_ids = self.dialog.checked_rows()
        self.assertEqual(len(row_ids), 4)

    def test_unticking_every_layer_of_a_tab_leaves_the_others(self):
        self.dialog.trees[1].topLevelItem(0).setCheckState(
            0, QtCore.Qt.CheckState.Unchecked)
        layers, _row_ids = self.dialog.checked_rows()
        self.assertEqual([layer.id for layer in layers], ['L02', 'L03', 'L04'])


class ExportTests(_DialogCase):
    def test_export_all_asks_for_a_folder_and_writes_every_layer(self):
        target = self.target('all')
        self.probe.answers['dir'].append(target)
        self.dialog.export_all()
        self.assertEqual(self.probe.kinds(), ['dir'])
        self.assertEqual(self.written(target),
                         ['L01.json', 'L02.json', 'L03.json', 'L04.json'])
        self.assertTrue(os.path.isfile(os.path.join(target, store.MANIFEST_NAME)))

    def test_a_cancelled_chooser_writes_nothing(self):
        self.probe.answers['dir'].append('')
        self.dialog.export_all()
        self.assertEqual(self.probe.kinds(), ['dir'])
        self.assertEqual(self.written(self.folder), [])

    def test_the_journal_folder_field_is_left_alone(self):
        before = self.dialog.workspace.text()
        target = self.target('chosen')
        self.probe.answers['dir'].append(target)
        self.dialog.export_all()
        self.assertEqual(self.dialog.workspace.text(), before)
        self.assertEqual(self.dialog._last_export_folder, target)

    def test_the_chooser_starts_at_the_last_export_folder(self):
        first = self.target('first')
        second = self.target('second')
        self.probe.answers['dir'].extend([first, second])
        self.dialog.export_all()
        self.dialog.export_all()
        starts = [call['args'][1] for call in self.probe.of('dir')]
        self.assertEqual(starts, [self.folder, first])

    def test_export_layer_writes_only_the_selected_layer(self):
        target = self.target('layer')
        self.select(1, 1)
        self.probe.answers['dir'].append(target)
        self.dialog.export_layer()
        self.assertEqual(self.written(target), ['L02.json'])

    def test_export_checked_skips_unticked_layers(self):
        target = self.target('checked')
        self.dialog.trees[1].topLevelItem(0).setCheckState(
            0, QtCore.Qt.CheckState.Unchecked)
        self.probe.answers['dir'].append(target)
        self.dialog.export_checked()
        self.assertEqual(self.written(target), ['L02.json', 'L03.json', 'L04.json'])

    def test_export_checked_skips_unticked_rows(self):
        target = self.target('rows')
        self.select(1, 0)
        self.dialog.tables[1].item(1, 0).setCheckState(
            QtCore.Qt.CheckState.Unchecked)
        self.probe.answers['dir'].append(target)
        self.dialog.export_checked()
        layer = store.read_layer(os.path.join(target, 'L01.json'))
        self.assertEqual([row.id for row in layer.rows], ['joint:skeleton:base_jnt'])

    def test_an_exported_file_carries_only_the_roots_its_rows_use(self):
        target = self.target('roots')
        self.probe.answers['dir'].append(target)
        self.dialog.export_all()
        layer = store.read_layer(os.path.join(target, 'L02.json'))
        self.assertEqual(layer.roots, {'system': SYSTEM})

    def test_export_layer_without_a_selection_only_says_so(self):
        self.probe.answers['dir'].append(self.path('never'))
        self.dialog.export_layer()
        self.assertEqual(self.probe.kinds(), ['info'])
        self.assertFalse(os.path.exists(self.path('never')))

    def test_export_checked_without_a_tick_only_says_so(self):
        self.untick_every_layer()
        self.probe.answers['dir'].append(self.path('never'))
        self.dialog.export_checked()
        self.assertEqual(self.probe.kinds(), ['info'])
        self.assertFalse(os.path.exists(self.path('never')))

    def test_export_all_without_layers_only_says_so(self):
        self.dialog.layers = []
        self.dialog.fill_trees()
        self.probe.answers['dir'].append(self.path('never'))
        self.dialog.export_all()
        self.assertEqual(self.probe.kinds(), ['info'])
        self.assertFalse(os.path.exists(self.path('never')))


class PlanTests(_DialogCase):
    def test_no_layers_only_says_so(self):
        self.dialog.layers = []
        self.dialog.fill_trees()
        self.dialog.show_plan()
        self.assertEqual(self.probe.kinds(), ['info'])

    def test_the_step_plan_lists_every_layer_in_dependency_order(self):
        self.dialog.show_plan()
        text = self.log()
        self.assertIn('step plan (every layer file): 4 step(s), dependency order', text)
        self.assertIn('comes after: L01', text)
        self.assertIn('next: 1/4 L01', text)
        self.assertIsNone(self.dialog._scene)

    def test_a_step_that_was_applied_is_marked_done(self):
        self.dialog._sync_step_signature()
        self.dialog._step_done = ['L01']
        self.dialog.show_plan()
        text = self.log()
        self.assertIn('[done]', text)
        self.assertIn('next: 2/4 L02', text)

    def test_a_plan_never_reaches_the_scene(self):
        self.dialog.show_plan()
        self.dialog.show_plan()
        self.assertIsNone(self.dialog._scene)
        self.assertEqual(self.probe.kinds(), [])


class ApplyGuardTests(_DialogCase):
    def test_apply_without_checked_rows_only_says_so(self):
        self.untick_every_layer()
        self.dialog.apply()
        self.assertEqual(self.probe.kinds(), ['info'])
        self.assertIsNone(self.dialog._scene)

    def test_apply_next_step_without_layers_only_says_so(self):
        self.dialog.layers = []
        self.dialog.fill_trees()
        self.dialog.apply_step()
        self.assertEqual(self.probe.kinds(), ['info'])
        self.assertIsNone(self.dialog._scene)

    def test_options_follow_the_checkboxes(self):
        options = self.dialog._apply_options('backup_before_apply.ma')
        self.assertEqual(options['on_error'], 'skip')
        self.assertEqual(options['journal_dir'],
                         os.path.join(self.folder, '.rig_layers', 'journals'))
        self.assertNotIn('backup_scene_path', options)
        self.dialog.skip_errors.setChecked(False)
        self.dialog.backup.setChecked(True)
        options = self.dialog._apply_options('backup_before_apply.ma')
        self.assertEqual(options['on_error'], 'rollback')
        self.assertEqual(options['backup_scene_path'],
                         os.path.join(self.folder, '.rig_layers',
                                      'backup_before_apply.ma'))

    def test_a_changed_layer_set_restarts_the_step_run(self):
        self.dialog._sync_step_signature()
        self.dialog._step_done = ['L01']
        self.dialog.layers = self.dialog.layers[:2]
        self.dialog._sync_step_signature()
        self.assertEqual(self.dialog._step_done, [])


class ImportTests(_DialogCase):
    def source(self, name='import_src'):
        path = self.path(name)
        os.makedirs(path, exist_ok=True)
        for layer in build_layers():
            store.write_layer(path, layer)
        return path

    def test_import_reads_the_chosen_files_in_order(self):
        src = self.source()
        self.dialog.layers = []
        self.dialog.fill_trees()
        self.probe.answers['files'].append(
            [os.path.join(src, 'L02.json'), os.path.join(src, 'L01.json')])
        self.dialog.import_layer()
        self.assertEqual([layer.id for layer in self.dialog.layers], ['L02', 'L01'])
        self.assertIn('imported 2 layer(s): L02, L01', self.log())

    def test_the_manifest_is_not_a_layer(self):
        src = self.source()
        store.write_manifest(src, Manifest(roots=dict(ROOTS)))
        self.dialog.layers = []
        self.probe.answers['files'].append(
            [os.path.join(src, store.MANIFEST_NAME)])
        self.dialog.import_layer()
        self.assertEqual(self.dialog.layers, [])
        self.assertIn('it is the manifest, not a layer', self.log())
        self.assertEqual(self.probe.kinds(), ['files'])

    def test_an_unreadable_file_is_reported_and_skipped(self):
        src = self.source()
        broken = self.path('broken.json')
        with open(broken, 'w', encoding='utf-8') as handle:
            handle.write('{ not json')
        self.dialog.layers = []
        self.probe.answers['files'].append([broken, os.path.join(src, 'L01.json')])
        self.dialog.import_layer()
        self.assertEqual([layer.id for layer in self.dialog.layers], ['L01'])
        self.assertIn('import failed for', self.log())

    def test_a_file_without_the_kind_record_warns(self):
        src = self.path('old')
        os.makedirs(src, exist_ok=True)
        old = _layer('L09', 1, 'skeleton', [
            _row('joint:skeleton:old_jnt', 'joint', 'skeleton', 'old_jnt',
                 'old_jnt', 'joint')])
        old.kinds_requested = []
        store.write_layer(src, old)
        self.dialog.layers = []
        self.probe.answers['files'].append([os.path.join(src, 'L09.json')])
        self.dialog.import_layer()
        self.assertIn('written before the captured kinds were recorded', self.log())

    def test_import_drops_legacy_mesh_rows_and_says_so(self):
        src = self.path('legacy')
        os.makedirs(src, exist_ok=True)
        old = _layer('L11', 4, 'system', [
            _row('mesh:system:guide_geo', 'mesh', 'system', 'guide_geo',
                 'guide_geo', 'transform'),
            _row('locator:system:guide_loc', 'locator', 'system', 'guide_loc',
                 'guide_loc', 'transform'),
        ])
        store.write_layer(src, old)
        self.dialog.layers = []
        self.probe.answers['files'].append([os.path.join(src, 'L11.json')])
        self.dialog.import_layer()
        layer = next(item for item in self.dialog.layers if item.id == 'L11')
        self.assertEqual([row.kind for row in layer.rows], ['locator'])
        self.assertIn('dropped 1', self.log())
        self.assertIn('mesh and skin are no longer', self.log())

    def test_import_adds_only_the_missing_root_keys(self):
        src = self.source()
        self.dialog.roots_table.setRowCount(0)
        self.dialog.layers = []
        self.probe.answers['files'].append([os.path.join(src, 'L02.json')])
        self.dialog.import_layer()
        self.assertEqual(self.dialog.roots(), {'system': SYSTEM})

    def test_import_keeps_a_conflicting_root_and_says_so(self):
        src = self.source()
        self.dialog.roots_table.setRowCount(0)
        self.dialog._insert_root_row('system', RIG + '|other_grp')
        self.dialog.layers = []
        self.probe.answers['files'].append([os.path.join(src, 'L02.json')])
        self.dialog.import_layer()
        self.assertEqual(self.dialog.roots()['system'], RIG + '|other_grp')
        self.assertIn('kept as', self.log())

    def test_import_reports_a_root_key_with_no_known_path(self):
        src = self.path('noroot')
        os.makedirs(src, exist_ok=True)
        layer = _layer('L10', 1, 'skeleton', [
            _row('joint:skeleton:new_jnt', 'joint', 'skeleton', 'new_jnt',
                 'new_jnt', 'joint')])
        layer.roots = {}
        store.write_layer(src, layer)
        self.dialog.roots_table.setRowCount(0)
        self.dialog.layers = []
        self.probe.answers['files'].append([os.path.join(src, 'L10.json')])
        self.dialog.import_layer()
        self.assertIn('no scene path for root key(s) skeleton', self.log())


class RootsAndProfileTests(_DialogCase):
    def test_load_profile_fills_the_non_empty_root_rows(self):
        profile = {'profile': 'test_profile',
                   'roots': {'skeleton': SKELETON, 'system': ''},
                   'aliases': {'upper': ['upper_alt']}}
        path = self.path('profile.json')
        with open(path, 'w', encoding='utf-8') as handle:
            json.dump(profile, handle)
        self.dialog.roots_table.setRowCount(0)
        self.probe.answers['file'].append(path)
        self.dialog.load_profile()
        self.assertEqual(self.dialog.roots(), {'skeleton': SKELETON})
        self.assertEqual(self.dialog.profile.get('aliases'), {'upper': ['upper_alt']})
        self.assertIn('profile loaded: ', self.log())

    def test_a_cancelled_profile_picker_changes_nothing(self):
        self.dialog.roots_table.setRowCount(0)
        self.probe.answers['file'].append('')
        self.dialog.load_profile()
        self.assertEqual(self.dialog.roots(), {})
        self.assertEqual(self.dialog.profile, {})

    def test_remove_root_drops_the_row_and_keeps_the_layers(self):
        self.dialog.roots_table.setRowCount(0)
        self.dialog._insert_root_row('skeleton', SKELETON)
        self.dialog.roots_table.setCurrentCell(0, 0)
        self.dialog.remove_root()
        self.assertEqual(self.dialog.roots(), {})
        self.assertEqual(len(self.dialog.layers), 4)
        self.assertIn('root removed: skeleton', self.log())


class RemoveLayerTests(_DialogCase):
    def test_remove_layer_drops_only_the_selected_layer(self):
        self.select(1, 1)
        self.dialog.remove_layer()
        self.assertEqual([layer.id for layer in self.dialog.layers],
                         ['L01', 'L03', 'L04'])
        self.assertIn('removed layer L02 from the list; scene and files unchanged',
                      self.log())
        # Remove layer only drops it from the list. Nothing is applied, so no
        # journal is written and the export folder stays empty. The refresh it
        # runs afterwards only reads the scene for the status column.
        self.assertEqual(self.written(self.folder), [])
        self.assertFalse(os.path.exists(os.path.join(self.folder, '.rig_layers')))

    def test_remove_layer_without_a_selection_only_says_so(self):
        for tab, _title in TABS:
            self.dialog.trees[tab].clearSelection()
        self.dialog.remove_layer()
        self.assertEqual(self.probe.kinds(), ['info'])
        self.assertEqual(len(self.dialog.layers), 4)


class ConstraintReleaseTests(_DialogCase):
    """Two ways to stop the checked constraints from driving, and one Restore."""

    NODE = SYSTEM + '|handle_grp|pc1'
    WEIGHT = NODE + '.handle_grp_w0'
    OUTPUT = NODE + '.constraintTranslateX'
    DESTINATION = SKELETON + '|base_jnt.translateX'
    DRIVER = RIG + '|switch_ctl.ik_fk'

    def setUp(self):
        super().setUp()
        self.scene = FakeScene()
        self.scene.add(RIG, 'transform')
        self.scene.add(SKELETON, 'transform', RIG)
        self.scene.add(SYSTEM, 'transform', RIG)
        self.scene.add(RIG + '|switch_ctl', 'transform', RIG,
                       attrs={'ik_fk': 1.0}, types={'ik_fk': 'double'})
        self.scene.add(SKELETON + '|base_jnt', 'joint', SKELETON)
        self.scene.add(SYSTEM + '|handle_grp', 'transform', SYSTEM)
        self.scene.add(self.NODE, 'pointConstraint', SYSTEM + '|handle_grp',
                       attrs={'handle_grp_w0': 1.0},
                       types={'handle_grp_w0': 'double'},
                       extra={'targets': [SYSTEM + '|handle_grp'],
                              'destination': SKELETON + '|base_jnt',
                              'axes': {}, 'settings': {},
                              'aliases': ['handle_grp_w0'], 'indices': [0]})
        self.scene.connect(self.OUTPUT, self.DESTINATION)
        self.dialog._scene = self.scene
        row = Row(id='constraint:system:handle_grp|pc1', kind='constraint',
                  ref=Ref(root='system', name='pc1', type='pointConstraint',
                          rel='handle_grp|pc1'),
                  structure={'type': 'pointConstraint', 'name': 'pc1',
                             'destination': Ref(root='skeleton', name='base_jnt',
                                                type='joint',
                                                rel='base_jnt').to_dict(),
                             'parent': Ref(root='system', name='handle_grp',
                                           type='transform',
                                           rel='handle_grp').to_dict(),
                             'targets': [], 'axes': {}, 'outputs': [],
                             'settings': {}, 'offset_policy': 'stored'},
                  source={'tool': 'capture'})
        self.dialog.layers = [_layer('L10', 3, 'system', [row])]
        self.dialog.fill_trees()

    def journals(self):
        return os.path.join(self.folder, '.rig_layers', 'journals')

    def test_release_zero_writes_every_weight_to_zero(self):
        self.dialog.release_constraints(RELEASE_ZERO)
        self.assertEqual(self.scene.get_attr(self.WEIGHT), 0.0)
        # The output stays connected, so the node and its wiring are untouched.
        self.assertEqual(self.scene.src_of(self.DESTINATION), self.OUTPUT)
        self.assertTrue(self.scene.exists(self.NODE))
        self.assertIn('released 1 constraint(s) by zero', self.log())

    def test_release_zero_cuts_a_weight_another_node_drives(self):
        self.scene.connect(self.DRIVER, self.WEIGHT)
        self.dialog.release_constraints(RELEASE_ZERO)
        self.assertEqual(self.scene.src_of(self.WEIGHT), '')
        self.assertEqual(self.scene.get_attr(self.WEIGHT), 0.0)

    def test_restore_puts_a_zero_release_back(self):
        self.scene.connect(self.DRIVER, self.WEIGHT)
        self.dialog.release_constraints(RELEASE_ZERO)
        self.dialog.restore_constraints()
        self.assertEqual(self.scene.get_attr(self.WEIGHT), 1.0)
        self.assertEqual(self.scene.src_of(self.WEIGHT), self.DRIVER)
        self.assertIn('restored 2 op(s) from the zero release', self.log())

    def test_release_disconnect_takes_the_outputs_off(self):
        self.dialog.release_constraints(RELEASE_DISCONNECT)
        self.assertEqual(self.scene.src_of(self.DESTINATION), '')
        self.assertEqual(self.scene.get_attr(self.WEIGHT), 1.0)
        self.assertIn('released 1 constraint(s) by disconnect', self.log())

    def test_restore_puts_a_disconnect_release_back(self):
        self.dialog.release_constraints(RELEASE_DISCONNECT)
        self.dialog.restore_constraints()
        self.assertEqual(self.scene.src_of(self.DESTINATION), self.OUTPUT)
        self.assertIn('restored 1 op(s) from the disconnect release', self.log())

    def test_the_release_journal_is_marked_reverted_after_a_restore(self):
        self.dialog.release_constraints(RELEASE_ZERO)
        self.assertEqual(len(Dialog._release_journals(self.journals())), 1)
        self.dialog.restore_constraints()
        self.assertEqual(Dialog._release_journals(self.journals()), [])

    def test_an_unticked_row_is_left_alone(self):
        self.select(3, 0)
        self.dialog.tables[3].item(0, 0).setCheckState(
            QtCore.Qt.CheckState.Unchecked)
        self.dialog.release_constraints(RELEASE_ZERO)
        self.assertEqual(self.scene.get_attr(self.WEIGHT), 1.0)
        self.assertEqual(self.probe.kinds(), ['info'])

    def test_an_unticked_layer_is_left_alone(self):
        self.dialog.trees[3].topLevelItem(0).setCheckState(
            0, QtCore.Qt.CheckState.Unchecked)
        self.dialog.release_constraints(RELEASE_ZERO)
        self.assertEqual(self.scene.get_attr(self.WEIGHT), 1.0)
        self.assertEqual(self.probe.kinds(), ['info'])

    def test_restore_without_a_release_only_says_so(self):
        self.dialog.restore_constraints()
        self.assertEqual(self.probe.kinds(), ['info'])
        self.assertEqual(self.scene.get_attr(self.WEIGHT), 1.0)

    def test_a_second_zero_press_says_it_is_already_released(self):
        self.dialog.release_constraints(RELEASE_ZERO)
        self.probe.calls = []
        self.dialog.release_constraints(RELEASE_ZERO)
        self.assertIn('already released', self.log())
        self.assertEqual(self.probe.kinds(), ['info'])
        # Nothing was written a second time, so the first journal is still the
        # open one and Restore can still undo it.
        self.assertEqual(len(Dialog._release_journals(self.journals())), 1)

    def test_a_second_disconnect_press_says_it_is_already_released(self):
        self.dialog.release_constraints(RELEASE_DISCONNECT)
        self.probe.calls = []
        self.dialog.release_constraints(RELEASE_DISCONNECT)
        self.assertIn('already released', self.log())
        self.assertEqual(self.probe.kinds(), ['info'])

    def test_a_constraint_without_a_target_has_nothing_to_release(self):
        self.scene.nodes[self.NODE]['extra']['aliases'] = []
        self.scene.disconnect(self.OUTPUT, self.DESTINATION)
        for mode in (RELEASE_ZERO, RELEASE_DISCONNECT):
            self.probe.calls = []
            self.dialog.release_constraints(mode)
            self.assertIn('nothing to release', self.log())
            self.assertEqual(self.probe.kinds(), ['info'])

    def test_a_locked_weight_is_reported_and_nothing_is_written(self):
        self.scene.set_locked(self.WEIGHT, True)
        self.dialog.release_constraints(RELEASE_ZERO)
        self.assertIn('is locked', self.log())
        self.assertEqual(self.probe.kinds(), ['info'])
        self.assertEqual(self.scene.get_attr(self.WEIGHT), 1.0)
        self.assertEqual(self.scene.src_of(self.DESTINATION), self.OUTPUT)

    def test_a_row_that_is_not_a_constraint_is_reported(self):
        self.dialog.layers[0].rows[0].ref = Ref(
            root='system', name='handle_grp', type='transform', rel='handle_grp')
        self.dialog.fill_trees()
        self.dialog.release_constraints(RELEASE_ZERO)
        self.assertIn('is a transform, not a constraint', self.log())
        self.assertEqual(self.probe.kinds(), ['info'])
        self.assertEqual(self.scene.get_attr(self.WEIGHT), 1.0)

    def test_a_second_restore_has_nothing_left_to_do(self):
        self.dialog.release_constraints(RELEASE_ZERO)
        self.dialog.restore_constraints()
        self.probe.calls = []
        self.dialog.restore_constraints()
        self.assertEqual(self.probe.kinds(), ['info'])
        self.assertEqual(self.scene.get_attr(self.WEIGHT), 1.0)

    def test_an_unknown_mode_is_refused(self):
        with self.assertRaises(ValueError):
            self.dialog.release_constraints('nodeState')
        self.assertEqual(self.scene.get_attr(self.WEIGHT), 1.0)



def main() -> int:
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    results_dir = os.path.join(ROOT, 'validation', 'results')
    os.makedirs(results_dir, exist_ok=True)
    summary = {'suite': 'rig_layers_dialog', 'tests': result.testsRun,
               'failures': len(result.failures), 'errors': len(result.errors),
               'skipped': len(result.skipped),
               'failed_names': [str(case) for case, _ in result.failures + result.errors]}
    with open(os.path.join(results_dir, 'rig_layers_dialog.json'), 'w',
              encoding='utf-8') as stream:
        json.dump(summary, stream, ensure_ascii=False, indent=2)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    raise SystemExit(main())
