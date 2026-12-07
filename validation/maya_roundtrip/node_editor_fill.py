"""Load the restored nodes into the visible Node Editor and report it.

Changes no scene data: it selects existing nodes, adds them to the editor and
writes what Maya reports to a file.
"""
import json
import os

import maya.cmds as cmds

OUT = r'G:/테스트/_rig_layers_validation/live/node_editor_fill.json'
EDITOR = 'nodeEditorPanel2NodeEditorEd'
NODES = [
    '|CHARACTER_RIG_GRP|SKELETON_GRP|root_drv_jnt|M_pelvis_drv_jnt|L_hip_drv_jnt',
    '|CHARACTER_RIG_GRP|SKELETON_GRP|root_drv_jnt|M_pelvis_drv_jnt|L_hip_drv_jnt|L_hip_drv_jnt_parentConstraint1',
    'L_hip_IK_jnt',
    'L_hip_FK_jnt',
]


def main():
    report = {'editor': EDITOR, 'steps': []}
    try:
        cmds.select(clear=True)
        for node in NODES:
            if cmds.objExists(node):
                cmds.select(node, add=True)
        selected = cmds.ls(selection=True, long=True) or []
        report['selected'] = selected
        cmds.nodeEditor(EDITOR, edit=True, addNode=selected)
        report['steps'].append('addNode')
        report['objectTypeUI'] = cmds.objectTypeUI(EDITOR)
        report['getNodeList'] = cmds.nodeEditor(EDITOR, query=True, getNodeList=True) or []
        report['ok'] = bool(report['getNodeList'])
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
