"""Render the dialog offscreen with real layers and save a screenshot.

    mayapy.exe dialog_plan_shot.py <layer_folder> <png_path>

Maya is not started: the plan needs only the layer files, so the dialog can be
built and looked at without a live session. Nothing is applied.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.dirname(os.path.dirname(HERE))
for _p in (TOOL, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from PySide6 import QtWidgets

from rig_layers.core import store
from rig_layers.ui.dialog import Dialog


def main():
    folder, png = sys.argv[1], sys.argv[2]
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dialog = Dialog()
    for path in store.list_layer_files(folder):
        dialog.layers.append(store.read_layer(path))
    dialog.fill_trees()
    dialog.show_plan()
    dialog.show_plan(1)
    dialog.show_plan(3)
    app.processEvents()
    dialog.resize(1280, 760)
    dialog.show()
    app.processEvents()
    dialog.grab().save(png)
    print("FOLDER")
    print("   prefilled", repr(dialog.workspace.text()))
    print("   folder()", repr(dialog.folder()))
    dialog.workspace.setText("")
    print("   cleared then folder()", repr(dialog.folder()))
    print("   field after", repr(dialog.workspace.text()))
    dialog.workspace.setText("D:/chosen_by_user")
    dialog._follow_default_folder()
    print("   user choice kept", repr(dialog.workspace.text()))
    print("TAB SELECTION")
    for tab in sorted(dialog.tab_buttons):
        layers, row_ids = dialog.tab_selection(tab)
        print("   tab", tab, len(layers), "layer(s)", len(row_ids), "row(s)",
              [layer.id for layer in layers])
    print("BUTTONS")
    for tab in sorted(dialog.tab_buttons):
        print("   tab", tab, repr(dialog.tab_buttons[tab].text()))
    print("LOG")
    print(dialog.log.toPlainText())
    print("SAVED", png, os.path.isfile(png))
    print("DONE")


if __name__ == "__main__":
    main()
