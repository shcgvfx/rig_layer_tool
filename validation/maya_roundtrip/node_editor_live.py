"""Put restored nodes into the Node Editor and report what the editor holds.

Read-only for the scene: it only selects nodes and adds them to the editor.
Writes the answer to a file because the JSON-RPC bridge loses stdout.
"""
import json
import os

import maya.cmds as cmds

OUT = r'G:/테스트/_rig_layers_validation/live/node_editor.json'
EDITOR = 'nodeEditorPanel1NodeEditorEd'
NODES = [
    '|CHARACTER_RIG_GRP|SKELETON_GRP|root_drv_jnt|M_pelvis_drv_jnt|L_hip_drv_jnt',
    '|CHARACTER_RIG_GRP|SKELETON_GRP|root_drv_jnt|M_pelvis_drv_jnt|L_hip_drv_jnt|L_hip_drv_jnt_parentConstraint1',
    'L_hip_IK_jnt',
    'L_hip_FK_jnt',
]


def main():
    report = {'editor': EDITOR, 'requested': NODES, 'steps': []}
    try:
        cmds.select(clear=True)
        for node in NODES:
            if cmds.objExists(node):
                cmds.select(node, add=True)
        report['selected'] = cmds.ls(selection=True, long=True) or []
        report['steps'].append('selected')
        try:
            cmds.nodeEditor(EDITOR, edit=True, addNode=report['selected'])
            report['steps'].append('addNode')
        except Exception as error:
            report['addNode_error'] = str(error)
            try:
                cmds.nodeEditor(EDITOR, edit=True, addSelected=True)
                report['steps'].append('addSelected')
            except Exception as second:
                report['addSelected_error'] = str(second)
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
