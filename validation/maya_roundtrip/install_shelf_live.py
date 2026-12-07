"""Refresh the RigLayers shelf button inside a running Maya.

Writes the result to a file because the JSON-RPC bridge loses the stdout of
a long call. The shelf tab is not selected, so the window the user is looking
at does not change.
"""
from __future__ import annotations

import json
import os
import sys

# The bridge runs this file through exec(), so __file__ is not defined. Take
# RIG_LAYER_TOOL_DIR, or the rig_layers package the session already imported.
TOOL = os.environ.get('RIG_LAYER_TOOL_DIR', '')
if not TOOL:
    try:
        import rig_layers
        TOOL = os.path.dirname(os.path.dirname(os.path.abspath(rig_layers.__file__)))
    except ImportError:
        raise RuntimeError('set RIG_LAYER_TOOL_DIR to the rig_layer_tool folder')
if TOOL not in sys.path:
    sys.path.insert(0, TOOL)

OUT = r'G:/테스트/_rig_layers_validation/live/shelf_install.json'


def main() -> int:
    import maya.cmds as cmds
    import rig_layers
    from rig_layers.shelf import install_shelf

    report = {'reload': rig_layers.reload_tool()}
    try:
        button = install_shelf.install(select=False, verbose=False)
        report['button'] = button
        report['command'] = cmds.shelfButton(button, query=True, command=True)
        report['source_type'] = cmds.shelfButton(button, query=True, sourceType=True)
        report['status'] = install_shelf.status()
        report['ok'] = 'rig_layers.launch()' in (report['command'] or '')
    except Exception as error:
        import traceback
        report['ok'] = False
        report['error'] = str(error)
        report['traceback'] = traceback.format_exc()

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
    return 0 if report.get('ok') else 1


# The bridge execs this file without __name__ == '__main__' and without __file__.
RESULT = main()
