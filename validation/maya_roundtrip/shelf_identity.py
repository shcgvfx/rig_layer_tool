"""Record whether install() edits the existing shelf button or replaces it.

Changes no scene data: it reads the button name, runs install() again and
writes both names plus the resulting command to a file.
"""
import json
import os

import maya.cmds as cmds

OUT = r'G:/테스트/_rig_layers_validation/live/shelf_identity.json'


def main():
    from rig_layers.shelf import install_shelf
    report = {}
    try:
        before = install_shelf.status()
        report['button_before'] = before.get('button')
        report['children_before'] = before.get('children')
        button = install_shelf.install(select=False, verbose=False)
        report['button_after'] = button
        after = install_shelf.status()
        report['children_after'] = after.get('children')
        report['command'] = cmds.shelfButton(button, query=True, command=True)
        report['edited_in_place'] = button == before.get('button')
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
