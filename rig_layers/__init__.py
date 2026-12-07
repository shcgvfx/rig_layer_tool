"""Rig layer JSON tool for Maya 2027.

Layer based export/import of rig data with reversible applies.
The package never imports maya at module import time; the scene adapter
imports maya.cmds lazily so the data model can be tested outside Maya.
"""
from __future__ import annotations

import os
import time

__version__ = '1.1.0'

__all__ = ['__version__', 'banner', 'reload_tool', 'source_stamp', 'ensure_fresh',
           'launch', 'show', 'install_shelf']

# When this module object was imported. A source file edited after that moment
# is newer than the code Maya is actually running.
_IMPORTED_AT = time.time()


def banner() -> str:
    """One line that proves which code Maya is actually running.

    A stale module cache has cost several Apply runs already: the dialog was
    reloaded from disk but the old classes stayed in sys.modules, so the log
    looked exactly like the run before the fix.
    """
    return 'rig_layers {} from {}'.format(
        __version__, os.path.dirname(os.path.abspath(__file__)))


def source_stamp() -> float:
    """Newest modification time of the package sources on disk."""
    newest = 0.0
    root = os.path.dirname(os.path.abspath(__file__))
    for folder, _dirs, names in os.walk(root):
        for name in names:
            if not name.endswith('.py'):
                continue
            try:
                newest = max(newest, os.path.getmtime(os.path.join(folder, name)))
            except OSError:
                continue
    return newest


def reload_tool() -> str:
    """Drop every rig_layers module and import the package again.

    importlib.reload keeps the old module objects alive for anything that
    already holds a reference, so a reload can silently leave the previous
    code running. Removing the entries from sys.modules and importing again is
    the only way to be sure. Returns the banner of the freshly imported code.
    """
    import importlib
    import sys

    dialog = sys.modules.get('rig_layers.ui.dialog')
    window = getattr(dialog, '_dialog', None) if dialog is not None else None
    if window is not None:
        try:
            window.close()
            window.deleteLater()
        except Exception:
            pass
    names = [name for name in list(sys.modules)
             if name == 'rig_layers' or name.startswith('rig_layers.')]
    for name in names:
        sys.modules.pop(name, None)
    importlib.invalidate_caches()
    module = importlib.import_module('rig_layers')
    # A file whose timestamp lies in the future would otherwise reload on
    # every single launch.
    module._IMPORTED_AT = max(time.time(), module.source_stamp())
    return module.banner()


def ensure_fresh() -> str:
    """Reload the package when its sources changed since it was imported.

    A shelf button imports once per Maya session, so every later edit on disk
    stays invisible and Apply keeps reporting the failure that was already
    fixed. Returns the banner of the code that is now loaded.
    """
    if source_stamp() > _IMPORTED_AT:
        return reload_tool()
    return banner()


def launch():
    """Open the dialog the way a shelf button has to: from the current code."""
    import sys

    print(ensure_fresh())
    module = sys.modules.get('rig_layers')
    if module is None:
        import importlib
        module = importlib.import_module('rig_layers')
    return module.show()


def show():
    """Open the layer dialog. Requires Maya."""
    from .ui import dialog
    return dialog.show()


def install_shelf(*args, **kwargs):
    """Add the shelf button. Requires Maya."""
    from .shelf import install_shelf as module
    return module.install(*args, **kwargs)
