"""Read the live RigLayers shelf button. Changes nothing."""
import json

OUT = r'G:/테스트/_rig_layers_validation/live_shelf_button.json'


def main():
    import maya.cmds as cmds
    from rig_layers.shelf import install_shelf
    info = install_shelf.status()
    result = {'shelf': info['shelf'], 'shelf_exists': info['shelf_exists'],
              'button': info['button'], 'error': info['error']}
    button = info['button']
    if button:
        result['label'] = cmds.shelfButton(button, query=True, label=True)
        result['command'] = cmds.shelfButton(button, query=True, command=True)
        result['sourceType'] = cmds.shelfButton(button, query=True, sourceType=True)
    result['expected_command'] = install_shelf.command_string()
    result['command_matches'] = result.get('command') == install_shelf.command_string()
    with open(OUT, 'w', encoding='utf-8') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    return result


RESULT = main()
