"""Add or remove the rig layers shelf button.

The tab is created with Maya's own addNewShelfTab and the button is built the
way scriptToShelf builds it. A plain shelfLayout without the shelf template
gives the buttons no cell size, so the tab renders empty even though the
button exists.
"""
from __future__ import annotations

import os
import sys

SHELF_NAME = 'safe_rig_tools'
BUTTON_LABEL = 'RigLayers'
BUTTON_IMAGE = 'pythonFamily.png'
ANNOTATION = 'Rig layer JSON export/import with reversible apply'


def package_parent() -> str:
    """Folder that contains the rig_layers package."""
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def ensure_path() -> str:
    parent = package_parent()
    if parent not in sys.path:
        sys.path.insert(0, parent)
    return parent


def command_string() -> str:
    parent = package_parent().replace('\\', '/')
    # launch() drops the modules an earlier click left in sys.modules, so a
    # fix on disk reaches the next Apply instead of the session after it.
    return ('import sys; p = r\'{path}\'\n'
            'if p not in sys.path: sys.path.insert(0, p)\n'
            'import rig_layers; rig_layers.launch()').format(path=parent)


def _shelf_top(mel) -> str:
    """Name of the shelfTabLayout that holds every shelf tab."""
    mel.eval('global string $gShelfTopLevel;')
    top = mel.eval('$tmp = $gShelfTopLevel')
    if not top:
        raise RuntimeError('$gShelfTopLevel is empty, the shelf UI is not available.')
    return top


def _shelf_path(cmds, shelf: str) -> str:
    try:
        return cmds.shelfLayout(shelf, query=True, fullPathName=True)
    except RuntimeError:
        return ''


def _children(cmds, shelf: str) -> list:
    try:
        return list(cmds.shelfLayout(shelf, query=True, childArray=True) or [])
    except RuntimeError:
        return []


def _find_button(cmds, shelf: str):
    for child in _children(cmds, shelf):
        try:
            if cmds.shelfButton(child, query=True, label=True) == BUTTON_LABEL:
                return child
        except RuntimeError:
            continue
    return None


def _create_shelf(mel, name: str) -> None:
    """Maya's own procedure: template, style, tab label, preferences, shelf file."""
    mel.eval('addNewShelfTab "{0}";'.format(name))


def _repair_shelf(mel, name: str) -> None:
    """Give an existing shelf the style and cell size of the other tabs."""
    mel.eval('string $rigLayersStyle = `getShelfStyle($gShelfTopLevel)`;'
             ' shelfStyle $rigLayersStyle "Small" "{0}";'.format(name))


def _button_flags(cmds, shelf: str) -> dict:
    """Style and cell size of the shelf, exactly what scriptToShelf uses."""
    def query(flag, default):
        try:
            value = cmds.shelfLayout(shelf, query=True, **{flag: True})
        except (RuntimeError, TypeError):
            return default
        return value if value else default

    return {'style': query('style', 'iconOnly'),
            'width': query('cellWidth', 36),
            'height': query('cellHeight', 36)}


def _select_tab(cmds, mel, top: str, shelf: str) -> bool:
    """Show the shelf tab. A newly created tab is not selected by default."""
    try:
        cmds.tabLayout(top, edit=True, selectTab=shelf)
        mel.eval('shelfTabChange();')
        return True
    except (RuntimeError, ValueError):
        return False


def _save_shelf(mel, name: str) -> bool:
    """Persist the shelf so the button survives a Maya restart."""
    script = """
string $rigLayersSep = `about -win` ? ";" : ":";
string $rigLayersDirs[] = stringToStringArray(`internalVar -userShelfDir`, $rigLayersSep);
string $rigLayersPref = `internalVar -userPrefDir`;
string $rigLayersTarget = "";
int $rigLayersIndex;
for ($rigLayersIndex = 0; $rigLayersIndex < size($rigLayersDirs); $rigLayersIndex++) {
    if (startsWith($rigLayersDirs[$rigLayersIndex], $rigLayersPref) &&
        endsWith($rigLayersDirs[$rigLayersIndex], "/prefs/shelves/")) {
        $rigLayersTarget = $rigLayersDirs[$rigLayersIndex] + "shelf_@NAME@";
        break;
    }
}
if ($rigLayersTarget != "") {
    saveShelf "@NAME@" $rigLayersTarget;
}
""".replace('@NAME@', name)
    try:
        mel.eval(script)
        return True
    except Exception as error:  # the button still works in this session
        print('shelf could not be saved: {}'.format(error))
        return False


def status(shelf_name: str = SHELF_NAME) -> dict:
    """Report where the button is. Changes nothing."""
    import maya.cmds as cmds
    import maya.mel as mel
    info = {'shelf': shelf_name, 'shelf_exists': False, 'shelf_path': '',
            'button': None, 'children': [], 'tabs': [], 'top': '',
            'selected_tab': '', 'error': ''}
    try:
        info['top'] = _shelf_top(mel)
    except Exception as error:  # report, never raise
        info['error'] = str(error)
    if cmds.shelfLayout(shelf_name, exists=True):
        info['shelf_exists'] = True
        info['shelf_path'] = _shelf_path(cmds, shelf_name)
        info['children'] = _children(cmds, shelf_name)
        info['button'] = _find_button(cmds, shelf_name)
    if info['top']:
        try:
            info['tabs'] = list(cmds.tabLayout(info['top'], query=True, childArray=True) or [])
            info['selected_tab'] = cmds.tabLayout(info['top'], query=True, selectTab=True)
        except RuntimeError as error:
            info['error'] = info['error'] or str(error)
    return info


def _create_button(cmds, shelf_name: str, parent: str):
    """Put a fresh RigLayers button on the shelf."""
    flags = _button_flags(cmds, shelf_name)
    try:
        return cmds.shelfButton(parent=parent,
                               label=BUTTON_LABEL, annotation=ANNOTATION,
                               command=command_string(), sourceType='python',
                               imageOverlayLabel=BUTTON_LABEL,
                               image1=BUTTON_IMAGE, **flags)
    except Exception:
        import traceback
        print('RigLayers button could not be created on shelf {0!r} (path {1!r}).'.format(
            shelf_name, parent))
        traceback.print_exc()
        raise


def _refresh_button(cmds, shelf_name: str, parent: str, button: str):
    """Rewrite the command of the button that is already on the shelf.

    install() used to leave an existing button alone, so a shelf written before
    launch() existed kept calling dialog.show() for good. That command imports
    the package Maya already holds in sys.modules, which is how a fix on disk
    failed to reach the next Apply. Editing in place keeps the button's
    position; a button that refuses the edit is replaced.
    """
    try:
        cmds.shelfButton(button, edit=True, command=command_string(),
                         sourceType='python', annotation=ANNOTATION,
                         imageOverlayLabel=BUTTON_LABEL, image1=BUTTON_IMAGE)
        return button
    except Exception as error:
        print('RigLayers button on shelf {0!r} kept its old command ({1}); replacing it.'.format(
            shelf_name, error))
    try:
        cmds.deleteUI(button)
    except Exception:
        import traceback
        print('RigLayers button on shelf {0!r} could not be replaced.'.format(shelf_name))
        traceback.print_exc()
        raise
    return _create_button(cmds, shelf_name, parent)


def install(shelf_name: str = SHELF_NAME, select: bool = True, verbose: bool = True) -> str:
    import maya.cmds as cmds
    import maya.mel as mel
    ensure_path()
    top = _shelf_top(mel)
    if cmds.shelfLayout(shelf_name, exists=True):
        _repair_shelf(mel, shelf_name)
    else:
        _create_shelf(mel, shelf_name)
    shelf_path = _shelf_path(cmds, shelf_name)
    button = _find_button(cmds, shelf_name)
    created = button is None
    if created:
        button = _create_button(cmds, shelf_name, shelf_path or shelf_name)
    else:
        button = _refresh_button(cmds, shelf_name, shelf_path or shelf_name, button)
    saved = _save_shelf(mel, shelf_name)
    shown = _select_tab(cmds, mel, top, shelf_name) if select else False
    if verbose:
        print('{0} shelf {1!r}: {2}'.format(
            'added RigLayers button to' if created else 'refreshed RigLayers button on',
            shelf_name, button))
        print('  shelf path: {0}'.format(shelf_path))
        print('  children: {0}'.format(_children(cmds, shelf_name)))
        print('  saved for next session: {0}'.format(saved))
        if not shown:
            print('  tab could not be selected; open the {0!r} tab by hand.'.format(shelf_name))
    return button


def uninstall(shelf_name: str = SHELF_NAME) -> int:
    import maya.cmds as cmds
    if not cmds.shelfLayout(shelf_name, exists=True):
        return 0
    removed = 0
    for child in _children(cmds, shelf_name):
        try:
            if cmds.shelfButton(child, query=True, label=True) == BUTTON_LABEL:
                cmds.deleteUI(child)
                removed += 1
        except RuntimeError:
            continue
    return removed


def remove_shelf(shelf_name: str) -> bool:
    """Delete a whole shelf tab with every button on it.

    Uses Maya's own deleteShelfTab, which asks for confirmation and cleans the
    shelf preferences. Only for tabs this tool created.
    """
    import maya.cmds as cmds
    import maya.mel as mel
    if not cmds.shelfLayout(shelf_name, exists=True):
        return False
    return bool(mel.eval('deleteShelfTab "{0}";'.format(shelf_name)))
