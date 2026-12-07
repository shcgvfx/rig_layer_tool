"""Entry point for rig_layer_tool.

Inside Maya (Script Editor), prefer the import form. It keeps __file__, so the
tool folder is found without any environment variable:

    import sys; sys.path.insert(0, r'<...>/rig_layer_tool'); import run
    run.run('show')        # open the layer dialog
    run.run('install')     # add the shelf button
    run.run('uninstall')   # remove the shelf button

The exec form works too. It has no __file__, so the folder comes from
RIG_LAYER_TOOL_DIR or from sys.path, and it opens the dialog right away:

    exec(open(r'<...>/rig_layer_tool/run.py').read())

Outside Maya:

    python run.py selftest     # offline validation, no Maya needed
    python run.py help
"""
from __future__ import annotations

import os
import sys

COMMANDS = ('show', 'install', 'uninstall', 'status', 'selftest', 'help')
MAYA_REQUIRED = ('show', 'install', 'uninstall', 'status')

USAGE = """rig_layer_tool entry point

  show        open the layer dialog (default, needs Maya)
  install     add the RigLayers shelf button (needs Maya)
  uninstall   remove the shelf button (needs Maya)
  status      report where the shelf button is (needs Maya)
  selftest    run the offline validation (no Maya)
  help        this text

Inside Maya, import the launcher so it knows its own folder:

    import sys; sys.path.insert(0, r'<...>/rig_layer_tool'); import run
    run.run('install')

Outside Maya:

    python run.py selftest
"""


def _is_tool_dir(path: str) -> bool:
    """True when path holds a usable rig_layers package.

    A folder check alone is not enough: a disabled or partial copy sitting
    elsewhere on sys.path must never win, so the package also has to carry
    the real __version__ marker and the modules the launcher needs.
    """
    if not path or not os.path.isdir(path):
        return False
    package = os.path.join(path, 'rig_layers')
    init = os.path.join(package, '__init__.py')
    if not (os.path.isfile(init)
            and os.path.isfile(os.path.join(package, 'core', 'schema.py'))
            and os.path.isfile(os.path.join(package, 'ui', 'dialog.py'))):
        return False
    try:
        with open(init, encoding='utf-8') as stream:
            return '__version__' in stream.read()
    except OSError:
        return False


def tool_dir() -> str:
    """Folder that contains the rig_layers package."""
    try:
        here = os.path.dirname(os.path.abspath(__file__))
    except NameError:
        here = ''
    if _is_tool_dir(here):
        return here
    env = os.environ.get('RIG_LAYER_TOOL_DIR', '')
    if _is_tool_dir(env):
        return os.path.abspath(env)
    for entry in sys.path:
        candidate = os.path.abspath(entry)
        if _is_tool_dir(candidate):
            return candidate
    raise SystemExit(
        'cannot locate rig_layer_tool: no folder on sys.path holds a usable '
        'rig_layers package.\nAdd the rig_layer_tool folder to sys.path, or '
        'set RIG_LAYER_TOOL_DIR.')


def ensure_path() -> str:
    path = tool_dir()
    if path not in sys.path:
        sys.path.insert(0, path)
    return path


def has_maya() -> bool:
    try:
        import maya.cmds  # noqa: F401
        return True
    except ImportError:
        return False


SUITES = ('test_rig_layers_offline.py', 'test_rig_layers_dependencies.py')


def selftest() -> int:
    """Run every offline validation suite in process and return its exit code."""
    root = ensure_path()
    import importlib.util
    worst = 0
    for name in SUITES:
        path = os.path.join(root, 'validation', name)
        if not os.path.isfile(path):
            print('offline validation not found: ' + path)
            return 2
        module_name = name[:-3]
        spec = importlib.util.spec_from_file_location(module_name, path)
        module = importlib.util.module_from_spec(spec)
        # main() looks itself up as sys.modules[__name__], so register first.
        sys.modules[spec.name] = module
        try:
            spec.loader.exec_module(module)
            worst = max(worst, int(module.main()))
        finally:
            sys.modules.pop(spec.name, None)
    return worst


def run(command: str = 'show'):
    """Execute one command. Returns a value for Maya commands, int for others."""
    command = (command or 'show').lower()
    if command not in COMMANDS:
        print('unknown command: {}\n'.format(command) + USAGE)
        return 2
    if command == 'help':
        print(USAGE)
        return 0
    if command == 'selftest':
        return selftest()
    root = tool_dir()
    if command in MAYA_REQUIRED and not has_maya():
        print('{} needs Maya. Open Maya and run:\n'
              "    import sys; sys.path.insert(0, r'{}'); import run; "
              "run.run('{}')".format(command, root, command))
        return 2
    ensure_path()
    if command == 'show':
        import rig_layers
        return rig_layers.launch()
    from rig_layers.shelf import install_shelf
    if command == 'install':
        return install_shelf.install()
    if command == 'status':
        print(install_shelf.status())
        return 0
    return install_shelf.uninstall()


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    command = argv[0] if argv else 'show'
    result = run(command)
    return result if isinstance(result, int) else 0


if __name__ == '__main__':
    if has_maya():
        # Script Editor or startup script: never read Maya's own argv.
        run('show')
    else:
        raise SystemExit(main())
