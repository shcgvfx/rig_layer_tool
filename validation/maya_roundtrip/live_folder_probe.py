"""Read the live dialog state. Changes nothing.

    python validation/maya_api_exec.py --port 7003 --file live_folder_probe.py

Reports which code Maya is running and what the Layer folder field holds, so a
live check does not have to reopen the dialog and drop the layers in it.
"""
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
OUT = r'G:/테스트/_rig_layers_validation/live_folder_probe.json'


def main():
    import sys
    if TOOL not in sys.path:
        sys.path.insert(0, TOOL)
    result = {}
    import rig_layers
    result['banner'] = rig_layers.banner()
    result['imported_at'] = rig_layers._IMPORTED_AT
    result['source_stamp'] = rig_layers.source_stamp()
    result['stale'] = rig_layers.source_stamp() > rig_layers._IMPORTED_AT
    dialog_module = sys.modules.get('rig_layers.ui.dialog')
    result['dialog_module_loaded'] = dialog_module is not None
    if dialog_module is not None:
        result['has_default_folder'] = hasattr(dialog_module.Dialog, '_default_folder')
        result['has_apply_tab'] = hasattr(dialog_module.Dialog, 'apply_tab')
        result['has_tab_selection'] = hasattr(dialog_module.Dialog, 'tab_selection')
        window = getattr(dialog_module, '_dialog', None)
        result['window_open'] = window is not None
        if window is not None:
            result['field_text'] = window.workspace.text()
            result['layers_loaded'] = len(window.layers)
            result['rows_loaded'] = sum(len(layer.rows) for layer in window.layers)
    with open(OUT, 'w', encoding='utf-8') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    return result


RESULT = main()
