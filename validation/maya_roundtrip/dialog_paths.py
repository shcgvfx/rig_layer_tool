"""Dialog-path checks in real Maya.

The round trip proves the core, but three dialog paths were not covered:

1. The MFnAnimCurve resolver. A Maya build whose maya.api package exposes
   OpenMayaAnim as an attribute pointing at OpenMaya made
   "import maya.api.OpenMayaAnim as oma" bind the wrong module, which blocked
   both driven keys. The alias is reproduced here and the round trip has to
   stay clean under it.
2. Revert. The import journals now carry reparent and rename ops, so the whole
   import has to be undoable.
3. capture_layer, the whole-root capture the removed Scan scene button used.

Run with mayapy:

    mayapy.exe dialog_paths.py <source.ma> <work_dir>
"""
import os
import shutil
import sys

import maya.standalone
maya.standalone.initialize(name='python')
import maya.cmds as cmds

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.dirname(os.path.dirname(HERE))
if TOOL not in sys.path:
    sys.path.insert(0, TOOL)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import roundtrip as rt
from rig_layers.core import capture as capture_mod
from rig_layers.core import journal as journal_mod
from rig_layers.core.identity import Resolver
from rig_layers.core.scene import MayaScene
from rig_layers.core.schema import tab_for_kinds
from rig_layers.ui import registration
from rig_layers.ui.dialog import DEFAULT_KINDS

GROUPS = rt.GROUPS


def dg_counts():
    return {t: len(cmds.ls(type=t) or []) for t in rt.DG_TYPES}


def deleted_baseline(source, work):
    """The dependency node counts of a scene whose three groups are gone.

    A full snapshot cannot be taken here because it walks the groups, so only
    the counts a revert has to restore are recorded.
    """
    copy = os.path.join(work, 'baseline_copy.ma')
    shutil.copy2(source, copy)
    cmds.file(copy, open=True, force=True)
    cmds.delete(GROUPS)
    return {'dg': dg_counts()}


def alias_check():
    """Reproduce the reported failure and prove the resolver survives it.

    The submodule has to be imported before the alias is planted, otherwise the
    import itself rebinds the package attribute and the alias never applies.
    """
    import maya.api as api
    import maya.api.OpenMaya  # noqa: F401
    import maya.api.OpenMayaAnim  # noqa: F401
    api.OpenMayaAnim = sys.modules['maya.api.OpenMaya']
    import maya.api.OpenMayaAnim as oma
    try:
        oma.MFnAnimCurve
        print('ALIAS not reproduced: the binding still carries MFnAnimCurve')
        return False
    except AttributeError as error:
        print('ALIAS reproduced:', error)
    scene = MayaScene()
    resolved = scene._anim_curve_class()
    print('RESOLVER found MFnAnimCurve:', resolved is not None,
          '| has input():', hasattr(resolved, 'input') if resolved else False)
    return resolved is not None


def revert_check(result, baseline):
    scene = result['scene']
    failed = []
    for path in reversed(result['journals']):
        report = journal_mod.revert(scene, path)
        print('REVERT', os.path.basename(path), 'ops', len(report['reverted']),
              'failed', len(report['failed']), 'problems', len(report['problems']))
        for item in report['failed'][:5]:
            print('   REVERT_FAILED', item)
        for item in report['problems'][:5]:
            print('   REVERT_PROBLEM', item)
        failed.extend(report['failed'])
    after = dg_counts()
    print('REVERT groups left:', [group for group in GROUPS if cmds.objExists(group)])
    print('REVERT dg after   ', after)
    print('REVERT dg baseline', baseline['dg'])
    print('REVERT dg equal:', after == baseline['dg'])
    for kind, count in after.items():
        if count != baseline['dg'].get(kind):
            print('   REVERT_DIFF', kind, baseline['dg'].get(kind), '->', count)
    print('REVERT failed ops', len(failed))


def scan_path_check(source, work):
    copy = os.path.join(work, 'scan_copy.ma')
    shutil.copy2(source, copy)
    cmds.file(copy, open=True, force=True)
    scene = MayaScene()
    roots = {}
    for path in GROUPS:
        roots[registration.unique_root_key(path, roots)] = path
    resolver = Resolver(scene, roots)
    for key in roots:
        for tab, kinds in DEFAULT_KINDS.items():
            layer_id = 'L{}_{}'.format(tab, key)
            scanned = capture_mod.capture_layer(
                scene, resolver, [key], kinds, layer_id, tab, key,
                name_policy={'suffixes': {}}, profile={})
            selected = capture_mod.capture_paths(
                scene, resolver, [roots[key]], kinds,
                registration.selection_layer_id(tab, key), tab, key,
                name_policy={'suffixes': {}}, profile={}, include_descendants=True)
            print('SCAN tab', tab, key, 'capture_layer rows', len(scanned.rows),
                  'capture_paths rows', len(selected.rows),
                  'kinds', scanned.kinds(), 'tab', tab_for_kinds(scanned.kinds()))


def main():
    source, work = sys.argv[1], sys.argv[2]
    if not os.path.isdir(work):
        os.makedirs(work)
    print('=== PHASE 0 baseline')
    baseline = deleted_baseline(source, work)
    print('BASELINE dg', baseline['dg'])
    print('=== PHASE 1 aliased module round trip')
    if not alias_check():
        print('RESULT alias could not be reproduced, resolver not exercised')
    result = rt.roundtrip(source, os.path.join(work, 'alias'), 'alias')
    print('=== PHASE 2 revert')
    revert_check(result, baseline)
    print('=== PHASE 3 scan path')
    scan_path_check(source, work)
    print('DONE')


if __name__ == '__main__':
    main()
