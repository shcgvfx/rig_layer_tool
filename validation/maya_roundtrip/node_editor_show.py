"""Make the Node Editor panel visible and re-probe how Maya reports it.

Changes no scene data: it only shows the panel that already holds the
restored nodes and writes what Maya reports about the editor to a file.
"""
import json
import os

import maya.cmds as cmds

OUT = r'G:/테스트/_rig_layers_validation/live/node_editor_show.json'


def main():
    report = {'steps': []}
    panel = 'nodeEditorPanel2'
    editor = panel + 'NodeEditorEd'
    try:
        if cmds.scriptedPanel(panel, exists=True):
            for flag in ('tearOff', 'init'):
                try:
                    cmds.scriptedPanel(panel, edit=True, **{flag: True})
                    report['steps'].append('scriptedPanel:' + flag)
                except Exception as error:
                    report.setdefault('scriptedPanel_error', {})[flag] = str(error)
        try:
            cmds.setFocus(panel)
            report['steps'].append('setFocus')
        except Exception as error:
            report['setFocus_error'] = str(error)
        report['objectTypeUI'] = cmds.objectTypeUI(editor)
        report['getNodeList'] = cmds.nodeEditor(editor, query=True, getNodeList=True) or []
        report['mcp_visible'] = cmds.objectTypeUI(editor) == 'nodeEditor'
        report['ok'] = True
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
