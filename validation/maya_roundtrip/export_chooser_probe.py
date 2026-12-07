"""Every export button asks for a folder at click time. Offscreen, no Maya.

    mayapy.exe export_chooser_probe.py <layer_folder> <work_dir> <json_path>

The directory chooser and the message box are replaced by recorders, so the
real dialog code runs and nothing waits for a human. A cancelled chooser has to
write nothing, and the Layer folder field has to stay where it was, because the
field also decides where Apply keeps its journals and its backup.
"""
import json
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.dirname(os.path.dirname(HERE))
for _p in (TOOL, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from PySide6 import QtCore, QtWidgets

from rig_layers.core import store
from rig_layers.ui.dialog import Dialog


def main():
    folder, work, out = sys.argv[1], sys.argv[2], sys.argv[3]
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dialog = Dialog()
    for path in store.list_layer_files(folder):
        dialog.layers.append(store.read_layer(path))
    dialog.fill_trees()

    calls = {'chooser': [], 'info': []}
    answers = []

    def fake_chooser(_parent, title, start, *_args, **_kwargs):
        calls['chooser'].append({'title': title, 'start': start})
        return answers.pop(0) if answers else ''

    def fake_info(_parent, title, text, *_args, **_kwargs):
        calls['info'].append({'title': title, 'text': text})
        return QtWidgets.QMessageBox.StandardButton.Ok

    QtWidgets.QFileDialog.getExistingDirectory = staticmethod(fake_chooser)
    QtWidgets.QMessageBox.information = staticmethod(fake_info)

    field = os.path.join(work, 'field_folder')
    dialog.workspace.setText(field)
    dialog._auto_folder = ''
    result = {'field_before': dialog.workspace.text(), 'calls': calls, 'cases': {}}

    def case(name, call, answer, target):
        # One answer per case, so a case that never asks cannot leak its answer
        # into the next one.
        answers[:] = [answer]
        before = set(store.list_layer_files(target)) if os.path.isdir(target) else set()
        entry = {'answer': answer, 'target': target}
        try:
            call()
        except Exception:
            entry['error'] = traceback.format_exc()
        entry['written'] = sorted(os.path.basename(p)
                                  for p in set(store.list_layer_files(target)) - before)
        entry['field_after'] = dialog.workspace.text()
        entry['last_export_folder'] = dialog._last_export_folder
        entry['chooser_calls'] = len(calls['chooser'])
        entry['info_calls'] = len(calls['info'])
        result['cases'][name] = entry

    tree = dialog.trees[dialog.current_tab()]
    tree.setCurrentItem(tree.topLevelItem(0))

    case('export_all_chosen', dialog.export_all,
         os.path.join(work, 'chosen_all'), os.path.join(work, 'chosen_all'))
    case('export_all_cancelled', dialog.export_all,
         '', os.path.join(work, 'cancelled'))
    case('export_layer_chosen', dialog.export_layer,
         os.path.join(work, 'chosen_layer'), os.path.join(work, 'chosen_layer'))
    tree.topLevelItem(0).setCheckState(0, QtCore.Qt.CheckState.Unchecked)
    case('export_checked_one_unticked', dialog.export_checked,
         os.path.join(work, 'chosen_checked'), os.path.join(work, 'chosen_checked'))

    # No layer selected in the tree: the button has to say so and must not ask
    # for a folder.
    tree.clearSelection()
    case('export_layer_nothing_selected', dialog.export_layer,
         os.path.join(work, 'never'), os.path.join(work, 'never'))

    # Nothing ticked anywhere: Export checked says so and must not ask for a
    # folder. checked_rows walks every tab, so every tab has to be unticked.
    for tab, _title in ((1, ''), (2, ''), (3, ''), (4, '')):
        other = dialog.trees[tab]
        for index in range(other.topLevelItemCount()):
            other.topLevelItem(index).setCheckState(0, QtCore.Qt.CheckState.Unchecked)
    case('export_checked_nothing_ticked', dialog.export_checked,
         os.path.join(work, 'never2'), os.path.join(work, 'never2'))

    # No layer at all.
    dialog.layers = []
    dialog.fill_trees()
    case('export_all_no_layers', dialog.export_all,
         os.path.join(work, 'never3'), os.path.join(work, 'never3'))

    with open(out, 'w', encoding='utf-8') as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print('DONE')


if __name__ == '__main__':
    main()
