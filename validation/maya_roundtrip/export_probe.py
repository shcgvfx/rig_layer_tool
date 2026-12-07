"""Does an export button really write files? Offscreen, no Maya started.

    mayapy.exe export_probe.py <layer_folder> <work_dir> <json_path>

The three export buttons are called the way the dialog calls them, so a
missing directory chooser shows up as "writes straight to the field" and a
broken write shows up as an exception.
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
    result = {'source_folder': folder,
              'layers': [layer.id for layer in dialog.layers],
              'rows': sum(len(layer.rows) for layer in dialog.layers)}

    def run(name, call, target):
        dialog.workspace.setText(target)
        dialog._auto_folder = ''
        before = set(store.list_layer_files(target))
        entry = {'target': target}
        try:
            call()
            entry['written'] = sorted(
                os.path.basename(p) for p in set(store.list_layer_files(target)) - before)
            entry['manifest'] = os.path.isfile(os.path.join(target, store.MANIFEST_NAME))
        except Exception:
            entry['error'] = traceback.format_exc()
        entry['field_after'] = dialog.workspace.text()
        result[name] = entry

    run('export_all', dialog.export_all, os.path.join(work, 'all'))
    run('export_checked', dialog.export_checked, os.path.join(work, 'checked'))
    tree = dialog.trees[dialog.current_tab()]
    if tree.topLevelItemCount():
        tree.setCurrentItem(tree.topLevelItem(0))
    run('export_layer', dialog.export_layer, os.path.join(work, 'layer'))

    # Export checked is only different from Export all when something is
    # unticked, so untick the first layer of the current tab and export again.
    if tree.topLevelItemCount():
        tree.topLevelItem(0).setCheckState(0, QtCore.Qt.CheckState.Unchecked)
    run('export_checked_one_layer_unticked', dialog.export_checked,
        os.path.join(work, 'checked_unticked'))

    with open(out, 'w', encoding='utf-8') as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print('DONE')


if __name__ == '__main__':
    main()
