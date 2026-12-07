"""Create a Node Editor panel, load the restored nodes and report it.

Adds no nodes to the scene: it selects existing ones and shows them in a
Node Editor. Writes the answer to a file because the JSON-RPC bridge loses
the stdout of a long call.
"""
import json
import os

import maya.cmds as cmds

OUT = r'G:/테스트/_rig_layers_validation/live/node_editor_open.json'
NODES = [
    '|CHARACTER_RIG_GRP|SKELETON_GRP|root_drv_jnt|M_pelvis_drv_jnt|L_hip_drv_jnt',
    '|CHARACTER_RIG_GRP|SKELETON_GRP|root_drv_jnt|M_pelvis_drv_jnt|L_hip_drv_jnt|L_hip_drv_jnt_parentConstraint1',
    'L_hip_IK_jnt',
    'L_hip_FK_jnt',
]


def main():
    report = {'steps': []}
    try:
        cmds.select(clear=True)
        for node in NODES:
            if cmds.objExists(node):
                cmds.select(node, add=True)
        report['selected'] = cmds.ls(selection=True, long=True) or []
        panel = cmds.scriptedPanel(type='nodeEditorPanel', label='Node Editor')
        report['panel'] = panel
        report['steps'].append('scriptedPanel')
        editor = panel + 'NodeEditorEd'
        if not cmds.nodeEditor(editor, exists=True):
            editor = 'nodeEditorPanel1NodeEditorEd'
        report['editor'] = editor
        cmds.nodeEditor(editor, edit=True, addNode=report['selected'])
        report['steps'].append('addNode')
        try:
            cmds.nodeEditor(editor, edit=True, fitView=True)
            report['steps'].append('fitView')
        except Exception as error:
            report['fitView_error'] = str(error)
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
