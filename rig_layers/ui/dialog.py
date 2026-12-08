"""Rig layer dialog: four tabs over one layer set.

Every mutation goes through core.apply, which writes a journal first, so the
Revert button works even after the undo stack is gone.
"""
from __future__ import annotations

import json
import os
from typing import Dict, List, Optional, Set, Tuple

from PySide6 import QtCore, QtWidgets

from .. import banner
from ..core import apply as apply_mod
from ..core import capture as capture_mod
from ..core import diff, journal, store
from ..core.identity import Resolver
from ..core.schema import OK, Layer, referenced_root_keys, tab_for_kinds
from . import registration

TABS = ((1, 'Joint'), (2, 'Joint + Controller'),
        (3, '+ Constraint / IK / Locator'), (4, '+ Driven key / Aux mesh'))
LAYER_COLUMNS = ('Use', 'Layer', 'Scope', 'Rows', 'Requires', 'Status')
ROW_COLUMNS = ('Use', 'Pose', 'Kind', 'Name', 'Type', 'Detail', 'Status', 'Reason')
DEFAULT_KINDS = {1: ('joint', 'transform'), 2: ('controller',),
                 3: ('constraint', 'ik_handle', 'locator', 'connection', 'utility'),
                 4: ('driven_key', 'mesh', 'skin')}


class Dialog(QtWidgets.QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('rigLayersDialog')
        self.setWindowTitle('Rig Layers - JSON export/import with reversible apply')
        self.resize(1280, 760)
        self.layers: List[Layer] = []
        self.statuses: Dict[str, Dict[str, str]] = {}
        # Step mode: the layer files "Apply next step" has already applied, and
        # the layer set they belong to, so a new import starts at step one.
        self._step_done = []
        self._step_signature = ()
        # One Apply button per tab, so a tab can be applied on its own.
        self.tab_buttons: Dict[int, QtWidgets.QPushButton] = {}
        self.profile: Dict[str, object] = {}
        # Layer id -> root key for the layers Register selection created, and the
        # root keys it added by itself. Unregister undoes exactly these.
        self._registered: Dict[str, str] = {}
        self._auto_roots: Set[str] = set()
        self._scene = None
        self._build_ui()
        # The folder a run really writes to has to be visible, so the field
        # starts on the default instead of falling back to it in silence.
        self._auto_folder = ''
        self._follow_default_folder()
        # Where the last export went. Only the export chooser reads it, so a
        # repeat export starts where the previous one landed.
        self._last_export_folder = ''

    # ------------------------------------------------------------------ setup
    def _add_stage(self, row, title: str, buttons) -> None:
        """Add one labelled stage group to a button row."""
        row.addWidget(QtWidgets.QLabel(title + ':'))
        for label, slot in buttons:
            button = QtWidgets.QPushButton(label)
            button.clicked.connect(slot)
            row.addWidget(button)
        row.addSpacing(14)

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        top = QtWidgets.QHBoxLayout()
        self.workspace = QtWidgets.QLineEdit()
        self.workspace.setPlaceholderText('Journal & backup folder (Browse... to change)')
        browse = QtWidgets.QPushButton('Browse...')
        browse.clicked.connect(self.browse_workspace)
        top.addWidget(QtWidgets.QLabel('Journal & backup folder'))
        top.addWidget(self.workspace, 1)
        top.addWidget(browse)
        layout.addLayout(top)

        roots_row = QtWidgets.QHBoxLayout()
        self.roots_table = QtWidgets.QTableWidget(0, 2)
        self.roots_table.setHorizontalHeaderLabels(('Root key', 'Scene path'))
        self.roots_table.horizontalHeader().setSectionResizeMode(
            QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        roots_row.addWidget(self.roots_table, 1)
        roots_buttons = QtWidgets.QVBoxLayout()
        for title, slot in (('Add root from selection', self.add_root),
                            ('Remove root', self.remove_root),
                            ('Load profile...', self.load_profile)):
            button = QtWidgets.QPushButton(title)
            button.clicked.connect(slot)
            roots_buttons.addWidget(button)
        roots_buttons.addStretch(1)
        roots_row.addLayout(roots_buttons)
        layout.addLayout(roots_row)

        self.tabs = QtWidgets.QTabWidget()
        self.trees: Dict[int, QtWidgets.QTreeWidget] = {}
        self.tables: Dict[int, QtWidgets.QTableWidget] = {}
        for tab, title in TABS:
            self.tabs.addTab(self._build_tab(tab), title)
        layout.addWidget(self.tabs, 1)

        options = QtWidgets.QHBoxLayout()
        self.backup = QtWidgets.QCheckBox('Save a scene copy before Apply (needs Maya write access)')
        self.backup.setChecked(False)
        self.include_children = QtWidgets.QCheckBox('Register selection with its children')
        self.include_children.setChecked(True)
        # A boundary parent sits outside every root, so no row describes it.
        # Ticked, Apply creates the missing groups as plain transforms and the
        # journal removes them again on Revert.
        self.create_boundary = QtWidgets.QCheckBox('Create missing boundary parents')
        self.create_boundary.setChecked(True)
        # A parent group inside a root that no row creates would otherwise
        # block every row under it. Ticked, Apply creates it as an empty
        # transform and the journal removes it again on Revert.
        self.create_parents = QtWidgets.QCheckBox('Create missing parent groups')
        self.create_parents.setChecked(True)
        # On by default: a failing row is reported and skipped so the rest of
        # the run still lands. Unticked, one failing row rolls the whole Apply
        # back.
        self.skip_errors = QtWidgets.QCheckBox('Skip rows that fail instead of rolling back')
        self.skip_errors.setChecked(True)
        options.addWidget(self.backup)
        options.addWidget(self.include_children)
        options.addWidget(self.create_boundary)
        options.addWidget(self.create_parents)
        options.addWidget(self.skip_errors)
        options.addStretch(1)
        layout.addLayout(options)
        # Grouped by stage: capture reads the scene, export writes JSON, import
        # reads JSON, apply is the only group that changes the scene.
        capture_row = QtWidgets.QHBoxLayout()
        self._add_stage(capture_row, 'Capture',
                        (('Register selection', self.register_selection),
                         ('Unregister selection', self.unregister_selection)))
        self._add_stage(capture_row, 'Export',
                        (('Export checked', self.export_checked),
                         ('Export all', self.export_all),
                         ('Export layer', self.export_layer)))
        capture_row.addStretch(1)
        layout.addLayout(capture_row)

        apply_row = QtWidgets.QHBoxLayout()
        self._add_stage(apply_row, 'Import', (('Import layers...', self.import_layer),))
        self._add_stage(apply_row, 'Apply',
                        (('Preview', self.preview), ('Apply', self.apply),
                         ('Apply next step', self.apply_step),
                         ('Show plan', lambda: self.show_plan()),
                         ('Revert...', self.revert)))
        apply_row.addStretch(1)
        for title, slot in (('Remove layer', self.remove_layer),
                            ('Refresh', self.refresh), ('Close', self.close)):
            button = QtWidgets.QPushButton(title)
            button.clicked.connect(slot)
            apply_row.addWidget(button)
        layout.addLayout(apply_row)
        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(170)
        layout.addWidget(self.log)

    def _build_tab(self, tab: int) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal, page)
        tree = QtWidgets.QTreeWidget()
        tree.setColumnCount(len(LAYER_COLUMNS))
        tree.setHeaderLabels(LAYER_COLUMNS)
        tree.setRootIsDecorated(False)
        tree.itemSelectionChanged.connect(lambda: self.fill_rows(tab))
        self.trees[tab] = tree
        table = QtWidgets.QTableWidget(0, len(ROW_COLUMNS))
        table.setHorizontalHeaderLabels(ROW_COLUMNS)
        table.horizontalHeader().setSectionResizeMode(
            QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        table.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        table.installEventFilter(self)
        self.tables[tab] = table
        splitter.addWidget(tree)
        splitter.addWidget(table)
        splitter.setStretchFactor(1, 1)
        page_layout = QtWidgets.QVBoxLayout(page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.addWidget(splitter)
        # This tab's own Apply, so a break can be pinned to one tab instead of
        # to one layer file or to the whole run.
        tab_row = QtWidgets.QHBoxLayout()
        apply_button = QtWidgets.QPushButton('Apply this tab only')
        apply_button.clicked.connect(lambda _checked=False, tab=tab: self.apply_tab(tab))
        self.tab_buttons[tab] = apply_button
        plan_button = QtWidgets.QPushButton('Show this tab plan')
        plan_button.clicked.connect(lambda _checked=False, tab=tab: self.show_plan(tab))
        tab_row.addWidget(apply_button)
        tab_row.addWidget(plan_button)
        tab_row.addStretch(1)
        page_layout.addLayout(tab_row)
        return page

    # ------------------------------------------------------------- utilities
    def scene(self):
        if self._scene is None:
            from ..core.scene import MayaScene
            self._scene = MayaScene()
        return self._scene

    def say(self, message: str) -> None:
        self.log.appendPlainText(message)
        print('[rig_layers] ' + message)

    def roots(self) -> Dict[str, str]:
        result: Dict[str, str] = {}
        for index in range(self.roots_table.rowCount()):
            key = self.roots_table.item(index, 0)
            path = self.roots_table.item(index, 1)
            if key and path and key.text().strip() and path.text().strip():
                result[key.text().strip()] = path.text().strip()
        return result

    def resolver(self) -> Resolver:
        aliases = self.profile.get('aliases') or {}
        return Resolver(self.scene(), self.roots(), aliases,
                        bool(self.profile.get('strip_numeric_suffix', False)))

    def apply_options(self) -> Dict[str, object]:
        """Options shared by the status pass and by Apply, so Preview matches Apply."""
        return {'create_boundary': self.create_boundary.isChecked(),
                'create_parents': self.create_parents.isChecked()}

    def _default_folder(self) -> str:
        """The folder a layer set lands in when nothing was chosen: <scene>_layers."""
        try:
            import maya.cmds as cmds
            scene = cmds.file(query=True, sceneName=True) or ''
        except Exception:
            # Outside Maya the dialog can still be built and inspected.
            scene = ''
        return store.default_directory(scene)

    def _follow_default_folder(self) -> None:
        """Keep the field on the default until the user picks a folder of their own.

        Opening another scene moves the default. A field the user has not
        touched follows it; a field they typed or browsed to is left alone.
        """
        default = self._default_folder()
        current = self.workspace.text().strip()
        if not current or current == self._auto_folder:
            self.workspace.setText(default)
            self._auto_folder = default

    def folder(self) -> str:
        """The folder the Apply journals and the scene backup go to.

        Export picks its own folder at click time and never reads this.

        The field is the source of truth. An empty field is filled with the
        default and reported, so the path a run really writes to is never
        invisible.
        """
        text = self.workspace.text().strip()
        if not text:
            text = self._default_folder()
            self.workspace.setText(text)
            self._auto_folder = text
            self.say('journal and backup folder was empty; using the default ' + text)
        return text

    def current_tab(self) -> int:
        return TABS[max(0, self.tabs.currentIndex())][0]

    def layers_for(self, tab: int) -> List[Layer]:
        return [layer for layer in self.layers if layer.tab == tab]

    def checked_rows(self) -> Tuple[List[Layer], List[str]]:
        layers: List[Layer] = []
        row_ids: List[str] = []
        for tab, _title in TABS:
            tree = self.trees[tab]
            for index in range(tree.topLevelItemCount()):
                item = tree.topLevelItem(index)
                layer = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
                if layer is None or item.checkState(0) != QtCore.Qt.CheckState.Checked:
                    continue
                layers.append(layer)
                row_ids.extend(row.id for row in layer.rows if row.use)
        return layers, row_ids

    # ------------------------------------------------------------- root/profile
    def add_root(self) -> None:
        import maya.cmds as cmds
        selection = cmds.ls(selection=True, long=True) or []
        if len(selection) != 1:
            QtWidgets.QMessageBox.warning(self, 'Roots', 'Select exactly one group.')
            return
        key, ok = QtWidgets.QInputDialog.getText(self, 'Root key',
                                                 'Key (skeleton, system, controls, envelop):')
        if not ok or not key.strip():
            return
        row = self.roots_table.rowCount()
        self.roots_table.insertRow(row)
        self.roots_table.setItem(row, 0, QtWidgets.QTableWidgetItem(key.strip()))
        self.roots_table.setItem(row, 1, QtWidgets.QTableWidgetItem(selection[0]))

    def remove_root(self) -> None:
        row = self.roots_table.currentRow()
        if row >= 0:
            item = self.roots_table.item(row, 0)
            key = item.text().strip() if item else ''
            self.roots_table.removeRow(row)
            if key:
                self._auto_roots.discard(key)
                self.say('root removed: {} (its layers stay listed; use Unregister '
                         'selection or Remove layer)'.format(key))

    def load_profile(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, 'Load profile', '', 'JSON (*.json)')
        if not path:
            return
        try:
            with open(path, 'r', encoding='utf-8-sig') as stream:
                self.profile = json.load(stream)
        except (OSError, ValueError) as error:
            QtWidgets.QMessageBox.warning(self, 'Profile', str(error))
            return
        for key, value in (self.profile.get('roots') or {}).items():
            if not value:
                continue
            row = self.roots_table.rowCount()
            self.roots_table.insertRow(row)
            self.roots_table.setItem(row, 0, QtWidgets.QTableWidgetItem(str(key)))
            self.roots_table.setItem(row, 1, QtWidgets.QTableWidgetItem(str(value)))
        self.say('profile loaded: ' + path)

    def browse_workspace(self) -> None:
        path = QtWidgets.QFileDialog.getExistingDirectory(
            self, 'Journal & backup folder', self.folder())
        if path:
            self.workspace.setText(path)
            # A chosen folder is the user's, so it no longer follows the scene.
            self._auto_folder = ''
            self.say('journal and backup folder set to ' + path)

    # ----------------------------------------------------------- selection
    def covering_root(self, path: str, roots: Dict[str, str]) -> str:
        """Key of the most specific root that contains path."""
        best_key, best_length = '', -1
        for key, root in roots.items():
            if path == root or path.startswith(root + '|'):
                if len(root) > best_length:
                    best_key, best_length = key, len(root)
        return best_key

    def unique_root_key(self, path: str, roots: Dict[str, str]) -> str:
        return registration.unique_root_key(path, roots)

    def _insert_root_row(self, key: str, path: str) -> None:
        row = self.roots_table.rowCount()
        self.roots_table.insertRow(row)
        self.roots_table.setItem(row, 0, QtWidgets.QTableWidgetItem(key))
        self.roots_table.setItem(row, 1, QtWidgets.QTableWidgetItem(path))

    def register_selection(self) -> None:
        """Fill the layers from the Outliner selection."""
        import maya.cmds as cmds
        selection = cmds.ls(selection=True, long=True) or []
        if not selection:
            QtWidgets.QMessageBox.warning(self, 'Register',
                                          'Select something in the Outliner first.')
            return
        roots = self.roots()
        added: List[str] = []
        for path in selection:
            if self.covering_root(path, roots):
                continue
            key = self.unique_root_key(path, roots)
            self._insert_root_row(key, path)
            roots[key] = path
            self._auto_roots.add(key)
            added.append(key)

        grouped: Dict[str, List[str]] = {}
        for path in selection:
            key = self.covering_root(path, roots)
            if key:
                grouped.setdefault(key, []).append(path)
        if not grouped:
            self.say('register: nothing could be mapped to a root')
            return

        resolver = self.resolver()
        created = []
        try:
            for key, paths in grouped.items():
                for tab, kinds in DEFAULT_KINDS.items():
                    layer_id = registration.selection_layer_id(tab, key)
                    layer = capture_mod.capture_paths(
                        self.scene(), resolver, paths, kinds, layer_id, tab, key,
                        name_policy={'suffixes': self.profile.get('suffixes') or {}},
                        profile=self.profile,
                        include_descendants=self.include_children.isChecked())
                    if not layer.rows:
                        continue
                    layer.tab = tab_for_kinds(layer.kinds())
                    self.layers = [item for item in self.layers if item.id != layer.id]
                    self.layers.append(layer)
                    self._registered[layer.id] = key
                    created.append('{} ({} rows)'.format(layer.id, len(layer.rows)))
                # The channel state is its own layer, listed last, so limits,
                # locks, visibility and the rotate order travel with the set
                # without touching the node rows that own the pose.
                layer_id = registration.channels_layer_id(key)
                layer = capture_mod.capture_paths(
                    self.scene(), resolver, paths, ('channels',), layer_id, 4, key,
                    name_policy={'suffixes': self.profile.get('suffixes') or {}},
                    profile=self.profile,
                    include_descendants=self.include_children.isChecked())
                if layer.rows:
                    layer.tab = tab_for_kinds(layer.kinds())
                    self.layers = [item for item in self.layers if item.id != layer.id]
                    self.layers.append(layer)
                    self._registered[layer.id] = key
                    created.append('{} ({} rows)'.format(layer.id, len(layer.rows)))
        except Exception as error:
            self.say('register failed: {}'.format(error))
            return
        if added:
            self.say('roots added: ' + ', '.join(added))
        self.say('registered: ' + (', '.join(created) or 'nothing found'))
        self.refresh()

    def unregister_selection(self) -> None:
        """Undo what Register selection did for the current selection.

        Matching runs against the rows of the registered layers, not against the
        roots table, so this still works after a root row was removed. Imported
        layers, hand added roots, exported files and the scene itself are left
        alone.
        """
        import maya.cmds as cmds
        selection = cmds.ls(selection=True, long=True) or []
        if not selection:
            QtWidgets.QMessageBox.warning(self, 'Unregister',
                                          'Select what you registered first.')
            return
        self.layers, removed, dropped = registration.unregister(
            self.layers, self._registered, selection, self._auto_roots)
        for layer_id in removed:
            self._registered.pop(layer_id, None)
        for key in dropped:
            self._auto_roots.discard(key)
            for index in range(self.roots_table.rowCount() - 1, -1, -1):
                item = self.roots_table.item(index, 0)
                if item and item.text().strip() == key:
                    self.roots_table.removeRow(index)
        self.refresh()
        if not removed:
            self.say('unregister: no registered layer contains the selection')
            return
        self.say('unregistered {} layer(s); scene and files unchanged'.format(len(removed)))
        if dropped:
            self.say('roots removed: ' + ', '.join(dropped))

    def remove_layer(self) -> None:
        """Drop the layer selected in the current tab from the list.

        The scene and any exported file stay untouched.
        """
        layer = self.selected_layer(self.current_tab())
        if layer is None:
            QtWidgets.QMessageBox.information(self, 'Remove layer',
                                              'Select a layer in the tree first.')
            return
        self.layers = [item for item in self.layers if item.id != layer.id]
        self._registered.pop(layer.id, None)
        self.refresh()
        self.say('removed layer {} from the list; scene and files unchanged'.format(layer.id))

    # ------------------------------------------------------------------ views
    def fill_trees(self) -> None:
        for tab, _title in TABS:
            tree = self.trees[tab]
            tree.clear()
            for layer in self.layers_for(tab):
                item = QtWidgets.QTreeWidgetItem()
                item.setText(1, layer.id)
                item.setText(2, layer.scope)
                item.setText(3, str(len(layer.rows)))
                item.setText(4, ', '.join(layer.requires))
                blocked = sum(1 for row in layer.rows
                              if self.statuses.get(row.id, {}).get('status') not in (OK, None))
                item.setText(5, 'ok' if not blocked else '{} blocked'.format(blocked))
                item.setFlags(item.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(0, QtCore.Qt.CheckState.Checked)
                item.setData(0, QtCore.Qt.ItemDataRole.UserRole, layer)
                tree.addTopLevelItem(item)
        self._update_tab_buttons()
        self.fill_rows(self.current_tab())

    def selected_layer(self, tab: int) -> Optional[Layer]:
        tree = self.trees[tab]
        items = tree.selectedItems()
        if not items:
            return None
        return items[0].data(0, QtCore.Qt.ItemDataRole.UserRole)

    def fill_rows(self, tab: int) -> None:
        table = self.tables[tab]
        # Keep ticks made before the selection changed.
        self.sync_table_state(table)
        table.setRowCount(0)
        layer = self.selected_layer(tab)
        if layer is None:
            return
        for row in layer.rows:
            index = table.rowCount()
            table.insertRow(index)
            use = QtWidgets.QTableWidgetItem()
            use.setFlags(use.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            use.setCheckState(QtCore.Qt.CheckState.Checked if row.use
                              else QtCore.Qt.CheckState.Unchecked)
            use.setData(QtCore.Qt.ItemDataRole.UserRole, row)
            table.setItem(index, 0, use)
            pose = QtWidgets.QTableWidgetItem()
            pose.setFlags(pose.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            pose.setCheckState(QtCore.Qt.CheckState.Checked if row.pose
                               else QtCore.Qt.CheckState.Unchecked)
            pose.setData(QtCore.Qt.ItemDataRole.UserRole, row)
            table.setItem(index, 1, pose)
            status = self.statuses.get(row.id, {})
            values = (row.kind, row.ref.name if row.ref else '',
                      row.ref.type if row.ref else '', diff.row_summary(row),
                      status.get('status', 'pending'), status.get('reason', ''))
            for column, value in enumerate(values, start=2):
                table.setItem(index, column, QtWidgets.QTableWidgetItem(str(value)))

    def eventFilter(self, watched, event):
        if (isinstance(watched, QtWidgets.QTableWidget)
                and event.type() == QtCore.QEvent.Type.KeyPress
                and event.key() == QtCore.Qt.Key.Key_Delete):
            self.exclude_selected(watched)
            return True
        return super().eventFilter(watched, event)

    def exclude_selected(self, table: QtWidgets.QTableWidget) -> None:
        count = 0
        for index in table.selectedIndexes():
            if index.column() != 0:
                continue
            item = table.item(index.row(), 0)
            row = item.data(QtCore.Qt.ItemDataRole.UserRole) if item else None
            if row is not None and row.use:
                row.use = False
                item.setCheckState(QtCore.Qt.CheckState.Unchecked)
                count += 1
        if count:
            self.say('excluded {} row(s) from the staged set; scene unchanged'.format(count))

    def sync_table_state(self, table: QtWidgets.QTableWidget) -> None:
        for index in range(table.rowCount()):
            use_item = table.item(index, 0)
            pose_item = table.item(index, 1)
            row = use_item.data(QtCore.Qt.ItemDataRole.UserRole) if use_item else None
            if row is None:
                continue
            row.use = use_item.checkState() == QtCore.Qt.CheckState.Checked
            row.pose = pose_item.checkState() == QtCore.Qt.CheckState.Checked

    # ---------------------------------------------------------------- actions
    def refresh(self) -> None:
        for tab, _title in TABS:
            self.sync_table_state(self.tables[tab])
        self._follow_default_folder()
        try:
            self.statuses = apply_mod.resolve_statuses(
                self.scene(), self.layers, self.resolver(), options=self.apply_options())
        except Exception as error:
            self.say('refresh failed: {}'.format(error))
            return
        self.fill_trees()
        blocked = sum(1 for item in self.statuses.values()
                      if item.get('status') not in (OK,))
        self.say('statuses: {} row(s), {} not applicable'.format(len(self.statuses), blocked))


    def import_layer(self) -> None:
        """Import one or many layer files chosen in one file dialog.

        Nothing in the scene changes here. A file that cannot be read is
        reported and skipped, so one bad file does not cost the whole import.
        """
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(self, 'Import layers', '',
                                                          'JSON (*.json)')
        if not paths:
            return
        imported: List[str] = []
        failed: List[str] = []
        for path in paths:
            if os.path.basename(path).lower() == store.MANIFEST_NAME:
                self.say('skipped {}: it is the manifest, not a layer'.format(path))
                continue
            try:
                layer = store.read_layer(path)
            except Exception as error:
                failed.append(path)
                self.say('import failed for {}: {}'.format(path, error))
                continue
            if not layer.kinds_requested:
                self.say('warning: {} was written before the captured kinds were '
                         'recorded, so it can be missing rows; re-export it before '
                         'Apply'.format(layer.id))
            self.layers = [item for item in self.layers if item.id != layer.id]
            self._registered.pop(layer.id, None)
            self.layers.append(layer)
            self.say('imported {} ({} rows) from {}'.format(layer.id, len(layer.rows), path))
            self._restore_roots(layer, path)
            imported.append(layer.id)
        if not imported:
            if failed:
                QtWidgets.QMessageBox.warning(self, 'Import',
                                              'No layer file could be read.')
            return
        # Two files can carry the same layer id; the later one replaced the
        # earlier, so the summary lists each id once.
        names = list(dict.fromkeys(imported))
        self.say('imported {} layer(s): {}'.format(len(names), ', '.join(names)))
        self.refresh()

    def _restore_roots(self, layer: Layer, path: str) -> None:
        """Bring back the root key -> scene path mapping an imported layer needs.

        A layer stores paths relative to a root, so without its roots every row
        is blocked with 'unknown root key' and the import applies nothing. The
        mapping comes from the layer file, or from the manifest beside it for
        files written before the layer carried its own roots. Rows added here
        are not auto roots, so Unregister selection leaves them alone.
        """
        available = dict(layer.roots)
        source = 'the layer file'
        if not available:
            available = store.roots_beside(path)
            source = 'manifest.json beside the layer'
        add, conflicts, unknown = registration.plan_import_roots(
            layer, available, self.roots())
        for key, root_path in add:
            self._insert_root_row(key, root_path)
            try:
                present = self.scene().exists(root_path)
            except Exception:
                present = True
            if present:
                self.say('root added from {}: {} -> {}'.format(source, key, root_path))
            else:
                self.say('root added from {}: {} -> {} (not in this scene yet; fix '
                         'the Scene path cell or use Add root from selection)'.format(
                             source, key, root_path))
        for key, current, wanted in conflicts:
            self.say('root {} kept as {} (the layer was captured with {})'.format(
                key, current, wanted))
        if unknown:
            self.say('no scene path for root key(s) {} in {}: add them with Add root '
                     'from selection, or import the layer from the folder it was '
                     'exported to'.format(', '.join(unknown), source))

    def _sync_all_tables(self) -> None:
        for tab, _title in TABS:
            self.sync_table_state(self.tables[tab])

    def _choose_export_folder(self) -> str:
        """Folder for one export, asked at click time the way Import asks for files.

        The Journal & backup folder field decides where Apply keeps its
        journals and its backup, so a folder picked here is used for this
        export only and the field is left alone. The chooser starts at the
        folder the last export went to, so a repeat export does not start over
        from the field.
        """
        start = self._last_export_folder or self.folder()
        path = QtWidgets.QFileDialog.getExistingDirectory(
            self, 'Export layers to folder', start)
        if path:
            self._last_export_folder = path
        return path

    def _export(self, layers: List[Layer], row_ids: Optional[set] = None,
                empty_note: str = 'nothing to export', folder: str = '') -> None:
        """Write layers to folder. row_ids None means every row.

        An empty folder falls back to the Journal & backup folder field, so the
        path a run really writes to is never invisible.
        """
        folder = folder or self.folder()
        roots = self.roots()
        written = []
        for layer in layers:
            keep = [row for row in layer.rows
                    if row_ids is None or row.id in row_ids]
            if not keep:
                continue
            export = Layer(id=layer.id, tab=layer.tab, scope=layer.scope,
                           requires=layer.requires, name_policy=layer.name_policy,
                           rows=keep, note=layer.note)
            # The file carries the roots its own rows need, so it can be applied
            # after being copied to another folder or another machine.
            export.roots = {key: roots[key] for key in referenced_root_keys(export)
                            if roots.get(key)}
            try:
                store.write_layer(folder, export)
                store.update_manifest(folder, export, self.roots(),
                                      profile=str(self.profile.get('profile', '')))
            except Exception as error:
                self.say('export failed for {}: {}'.format(layer.id, error))
                continue
            written.append('{} ({} rows)'.format(layer.id, len(keep)))
        self.say('exported: ' + (', '.join(written) or empty_note) + ' -> ' + folder)

    def export_checked(self) -> None:
        """Export the checked layers and their checked rows to a chosen folder."""
        self._sync_all_tables()
        layers, row_ids = self.checked_rows()
        if not layers:
            QtWidgets.QMessageBox.information(self, 'Export checked',
                                              'Tick a layer in the tree first.')
            return
        folder = self._choose_export_folder()
        if not folder:
            return
        self._export(layers, set(row_ids), 'nothing checked', folder)

    def export_all(self) -> None:
        """Export every listed layer with every row, ticked or not, to a chosen folder."""
        self._sync_all_tables()
        if not self.layers:
            QtWidgets.QMessageBox.information(self, 'Export all',
                                              'No layer to export.')
            return
        folder = self._choose_export_folder()
        if not folder:
            return
        self._export(list(self.layers), None, 'no layers', folder)

    def export_layer(self) -> None:
        """Export the layer selected in the current tab to a chosen folder."""
        self._sync_all_tables()
        layer = self.selected_layer(self.current_tab())
        if layer is None:
            QtWidgets.QMessageBox.information(self, 'Export layer',
                                              'Select a layer in the tree first.')
            return
        folder = self._choose_export_folder()
        if not folder:
            return
        self._export([layer], None, 'nothing to export', folder)

    def preview(self) -> None:
        self.refresh()
        lines = []
        for row_id, status in sorted(self.statuses.items()):
            if status.get('status') == OK:
                continue
            lines.append('{} [{}] {}'.format(row_id, status.get('status'),
                                             status.get('reason', '')))
        self.say('preview (no scene change):\n' + ('\n'.join(lines) or 'all rows applicable'))

    # ------------------------------------------------------------------ plans
    def _sync_step_signature(self) -> None:
        """Forget the applied steps when the layer set is no longer the same one."""
        signature = tuple(layer.id for layer in self.layers)
        if signature != self._step_signature:
            self._step_signature = signature
            self._step_done = []

    def _update_tab_buttons(self) -> None:
        """Say on the button what a tab apply would run."""
        for tab, _title in TABS:
            button = self.tab_buttons.get(tab)
            if button is None:
                continue
            layers = self.layers_for(tab)
            rows = sum(len(layer.rows) for layer in layers)
            button.setText('Apply this tab only ({} layer(s), {} row(s))'.format(
                len(layers), rows))

    def _plan_text(self, title: str, steps: List[Dict[str, object]]) -> str:
        """One block of text for a step plan. Nothing in the scene changes."""
        lines = ['{}: {} step(s), dependency order'.format(title, len(steps))]
        for step in steps:
            lines.append('  {:>2}/{:<2} [{}] tab {} {:20s} {:>4} row(s)  {}'.format(
                step['index'], len(steps), 'done' if step['done'] else 'todo',
                step['tab'], step['id'], step['rows'], ', '.join(step['kinds'])))
            if step['after']:
                lines.append('        comes after: ' + ', '.join(step['after']))
            if step['cycle']:
                lines.append('        reference cycle with: {}; the order between them '
                             'is the list order, not a forced one'.format(
                                 ', '.join(step['cycle'])))
            for other, count in sorted(step['outside_rows'].items()):
                lines.append('        {} row(s) need a node from {}, which is not in '
                             'this run (already in the scene: fine; not there yet: '
                             'placeholder group or skipped)'.format(count, other))
        pending = [step for step in steps if not step['done']]
        if pending:
            first = pending[0]
            lines.append('next: {}/{} {} (tab {}, {} row(s), kinds {})'.format(
                first['index'], len(steps), first['id'], first['tab'], first['rows'],
                ', '.join(first['kinds'])))
        else:
            lines.append('every step in this plan has already been applied')
        return '\n'.join(lines)

    def show_plan(self, tab: Optional[int] = None) -> None:
        """Print what Apply next step, or one tab apply, would do. Changes nothing."""
        for other, _title in TABS:
            self.sync_table_state(self.tables[other])
        self._sync_step_signature()
        if not self.layers:
            QtWidgets.QMessageBox.information(self, 'Plan', 'No layers.')
            return
        if tab is None:
            self.say(self._plan_text(
                'step plan (every layer file)',
                apply_mod.plan_steps(self.layers, None, self._step_done)))
            return
        subset = self.layers_for(tab)
        if not subset:
            self.say('tab {} plan: this tab holds no layer'.format(tab))
            return
        self.say(self._plan_text(
            'tab {} plan (this tab only)'.format(tab),
            apply_mod.plan_steps(self.layers, subset, self._step_done)))

    def _apply_options(self, backup_name: str) -> Dict[str, object]:
        folder = self.folder()
        options: Dict[str, object] = {
            'journal_dir': os.path.join(folder, '.rig_layers', 'journals'),
            'on_error': 'skip' if self.skip_errors.isChecked() else 'rollback',
            'create_boundary': self.create_boundary.isChecked(),
            'create_parents': self.create_parents.isChecked()}
        if self.backup.isChecked():
            options['backup_scene_path'] = os.path.join(
                folder, '.rig_layers', backup_name)
        return options

    def _run_apply(self, label: str, layers: List[Layer], row_ids: List[str],
                   backup_name: str) -> bool:
        """One journalled apply. False when the run was rolled back."""
        # The banner goes first so a stale module cache is visible in the log
        # instead of looking like the previous run.
        self.say(banner())
        try:
            report = apply_mod.apply_rows(self.scene(), layers, self.resolver(), row_ids,
                                          self._apply_options(backup_name))
        except Exception as error:
            self.say('{} failed and was rolled back: {}'.format(label, error))
            self.refresh()
            return False
        self.say(report.to_text())
        reasons: Dict[str, int] = {}
        for item in report.skipped:
            key = '{} | {}'.format(item['status'], item['reason'][:80])
            reasons[key] = reasons.get(key, 0) + 1
        for key, count in sorted(reasons.items(), key=lambda pair: -pair[1])[:10]:
            self.say('   {} skipped {}: {}'.format(label, count, key))
        return True

    def tab_selection(self, tab: int) -> Tuple[List[Layer], List[str]]:
        """The checked layers and rows of one tab, exactly as apply_tab runs them."""
        tree = self.trees[tab]
        layers: List[Layer] = []
        row_ids: List[str] = []
        for index in range(tree.topLevelItemCount()):
            item = tree.topLevelItem(index)
            layer = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
            if layer is None or item.checkState(0) != QtCore.Qt.CheckState.Checked:
                continue
            layers.append(layer)
            row_ids.extend(row.id for row in layer.rows if row.use)
        return layers, row_ids

    def apply_tab(self, tab: int) -> None:
        """Apply only the layers listed in one tab, in one journalled run.

        The run is exactly that tab's checked layers and rows, so a break can be
        pinned to a tab instead of to a layer file or to the whole set. Rows that
        point at a node another tab creates are named in the plan first: with
        "Create missing parent groups" on they land on an empty transform that the
        other tab fills in later, and with it off they come back as skipped.
        """
        for other, _title in TABS:
            self.sync_table_state(self.tables[other])
        self._sync_step_signature()
        layers, row_ids = self.tab_selection(tab)
        if not row_ids:
            QtWidgets.QMessageBox.information(
                self, 'Apply tab', 'No checked rows in tab {}.'.format(tab))
            return
        self.say(self._plan_text(
            'tab {} apply (this tab only)'.format(tab),
            apply_mod.plan_steps(self.layers, layers, self._step_done)))
        if not self._run_apply('tab {}'.format(tab), layers, row_ids,
                               'backup_before_tab_{}.ma'.format(tab)):
            return
        for layer in layers:
            if layer.id not in self._step_done:
                self._step_done.append(layer.id)
        self.refresh()

    def apply(self) -> None:
        for tab, _title in TABS:
            self.sync_table_state(self.tables[tab])
        self._sync_step_signature()
        layers, row_ids = self.checked_rows()
        if not row_ids:
            QtWidgets.QMessageBox.information(self, 'Apply', 'No checked rows.')
            return
        if not self._run_apply('apply', layers, row_ids, 'backup_before_apply.ma'):
            return
        # A full Apply has run these layers, so Apply next step continues from
        # the first layer that is still pending instead of repeating them.
        for layer in layers:
            if layer.id not in self._step_done:
                self._step_done.append(layer.id)
        self.refresh()

    def apply_step(self) -> None:
        """Apply the next layer file on its own.

        One apply per layer file, in the order the layers depend on each other,
        so a run that breaks can be pinned to the step that broke it. Every step
        writes its own journal, so Revert... undoes one step at a time. A row
        that needs a node from a layer that is still pending is reported as
        skipped; that is the step order showing, not a failure.
        """
        for tab, _title in TABS:
            self.sync_table_state(self.tables[tab])
        if not self.layers:
            QtWidgets.QMessageBox.information(self, 'Apply next step', 'No layers.')
            return
        self._sync_step_signature()
        steps = apply_mod.plan_steps(self.layers, None, self._step_done)
        pending = [step for step in steps if not step['done']]
        if not pending:
            self.say('step mode: every layer has been applied; Revert... undoes the last step')
            return
        if not self._step_done:
            # The first step of a run shows the whole plan, so the order is
            # visible before anything is applied.
            self.say(self._plan_text('step plan (every layer file)', steps))
        step = pending[0]
        layer = next(item for item in self.layers if item.id == step['id'])
        row_ids = [row.id for row in layer.rows if row.use]
        if not row_ids:
            self.say('step {}/{}: {} has no checked rows; nothing applied'.format(
                step['index'], len(steps), layer.id))
            self._step_done.append(layer.id)
            return
        self.say('step {}/{}: {} (tab {}, {} row(s), kinds {})'.format(
            step['index'], len(steps), layer.id, layer.tab, len(row_ids),
            ', '.join(step['kinds'])))
        if not self._run_apply('step {}'.format(layer.id), [layer], row_ids,
                               'backup_before_step_{}.ma'.format(layer.id)):
            return
        self._step_done.append(layer.id)
        self.refresh()

    def revert(self) -> None:
        folder = os.path.join(self.folder(), '.rig_layers', 'journals')
        paths = journal.Journal.list_journals(folder)
        if not paths:
            QtWidgets.QMessageBox.information(self, 'Revert', 'No journal in ' + folder)
            return
        choice, ok = QtWidgets.QInputDialog.getItem(
            self, 'Revert', 'Journal (newest last):',
            [os.path.basename(path) for path in paths], len(paths) - 1, False)
        if not ok:
            return
        path = os.path.join(folder, choice)
        try:
            report = journal.revert(self.scene(), path)
        except journal.JournalError as error:
            answer = QtWidgets.QMessageBox.question(
                self, 'Revert', '{}\n\nForce the revert anyway?'.format(error))
            if answer != QtWidgets.QMessageBox.StandardButton.Yes:
                return
            report = journal.revert(self.scene(), path, force=True)
        self.say('reverted {} op(s) from {}; failed {}'.format(
            len(report['reverted']), choice, len(report['failed'])))
        # A journal does not say which layers it covered, so the applied-step
        # record is dropped: Apply next step starts again from step one.
        self._step_done = []
        self._step_signature = ()
        self.refresh()


_dialog = None


def show():
    """Open the dialog. Closes any previous instance."""
    global _dialog
    from maya import OpenMayaUI
    from shiboken6 import wrapInstance
    if _dialog is not None:
        try:
            _dialog.close()
            _dialog.deleteLater()
        except RuntimeError:
            pass
    pointer = OpenMayaUI.MQtUtil.mainWindow()
    parent = wrapInstance(int(pointer), QtWidgets.QWidget) if pointer else None
    _dialog = Dialog(parent)
    _dialog.say(banner())
    _dialog.show()
    return _dialog
