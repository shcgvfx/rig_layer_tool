"""Ask Maya directly what each Node Editor holds.

The MCP editor scope reads cmds.nodeEditor(editor, query=True, getNodeList=True)
and only accepts editors that lsUI reports with objectTypeUI == "nodeEditor".
This probe writes both answers to a file so the empty MCP result can be
explained instead of guessed. It changes nothing in the scene.
"""
import json
import os

import maya.cmds as cmds

OUT = r'G:/테스트/_rig_layers_validation/live/node_editor_probe.json'


def main():
    report = {'editors': {}, 'lsUI': []}
    try:
        all_editors = list(cmds.lsUI(editors=True) or [])
        report['lsUI'] = all_editors
        for name in all_editors:
            try:
                kind = cmds.objectTypeUI(name)
            except Exception as error:
                kind = 'error: {}'.format(error)
            if kind != 'nodeEditor':
                continue
            entry = {'objectTypeUI': kind}
            try:
                entry['getNodeList'] = cmds.nodeEditor(name, query=True, getNodeList=True) or []
            except Exception as error:
                entry['getNodeList_error'] = str(error)
            report['editors'][name] = entry
        for extra in ('nodeEditorPanel1NodeEditorEd', 'nodeEditorPanel2NodeEditorEd'):
            if extra in report['editors']:
                continue
            entry = {'not_in_lsUI': True}
            try:
                entry['objectTypeUI'] = cmds.objectTypeUI(extra)
            except Exception as error:
                entry['objectTypeUI_error'] = str(error)
            try:
                entry['getNodeList'] = cmds.nodeEditor(extra, query=True, getNodeList=True) or []
            except Exception as error:
                entry['getNodeList_error'] = str(error)
            report['editors'][extra] = entry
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
