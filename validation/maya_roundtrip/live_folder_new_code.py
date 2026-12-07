"""Check the new dialog source in the live session without touching the open one.

    python validation/maya_api_exec.py --port 7003 --file live_folder_new_code.py

The dialog the user has open holds loaded layers, and launch() would close it to
reload. This loads dialog.py under a second module name instead, builds a hidden
instance and reads its Layer folder field. Nothing is shown and nothing else is
changed.
"""
import importlib.util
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
OUT = r'G:/테스트/_rig_layers_validation/live_folder_new_code.json'


def main():
    import sys
    if TOOL not in sys.path:
        sys.path.insert(0, TOOL)
    import rig_layers.ui  # noqa: F401  the package the relative imports need
    path = os.path.join(TOOL, 'rig_layers', 'ui', 'dialog.py')
    spec = importlib.util.spec_from_file_location('rig_layers.ui.dialog_probe', path)
    module = importlib.util.module_from_spec(spec)
    module.__package__ = 'rig_layers.ui'
    sys.modules['rig_layers.ui.dialog_probe'] = module
    spec.loader.exec_module(module)

    import maya.cmds as cmds
    result = {'scene': cmds.file(query=True, sceneName=True) or '',
              'has_default_folder': hasattr(module.Dialog, '_default_folder'),
              'has_apply_tab': hasattr(module.Dialog, 'apply_tab')}
    probe = module.Dialog()
    result['new_field_text'] = probe.workspace.text()
    result['new_folder'] = probe.folder()
    result['field_after_folder'] = probe.workspace.text()
    probe.deleteLater()

    with open(OUT, 'w', encoding='utf-8') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    return result


RESULT = main()
