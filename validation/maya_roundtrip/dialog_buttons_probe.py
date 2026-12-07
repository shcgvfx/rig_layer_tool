"""List every button the dialog builds, offscreen, without starting Maya.

    mayapy.exe dialog_buttons_probe.py <json_path>

Used to prove that a button was added or removed without touching a live
session. Nothing is captured, exported or applied.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.dirname(os.path.dirname(HERE))
for _p in (TOOL, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from PySide6 import QtWidgets

from rig_layers.ui.dialog import Dialog


def main():
    out = sys.argv[1]
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dialog = Dialog()
    app.processEvents()
    labels = [b.text() for b in dialog.findChildren(QtWidgets.QPushButton)]
    result = {
        'buttons': labels,
        'labels': [w.text() for w in dialog.findChildren(QtWidgets.QLabel)],
        'workspace_placeholder': dialog.workspace.placeholderText(),
        'has_scan_button': any('scan' in text.lower() for text in labels),
        'has_scan_method': hasattr(dialog, 'scan'),
        'has_scene_roots_method': hasattr(dialog, 'scene_roots'),
        'has_scanned_attr': hasattr(dialog, '_scanned'),
        'has_register_selection': hasattr(dialog, 'register_selection'),
        'has_show_plan': hasattr(dialog, 'show_plan'),
        'has_apply_tab': hasattr(dialog, 'apply_tab'),
        'tab_buttons': sorted(dialog.tab_buttons),
    }
    with open(out, 'w', encoding='utf-8') as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print('DONE')


if __name__ == '__main__':
    main()
