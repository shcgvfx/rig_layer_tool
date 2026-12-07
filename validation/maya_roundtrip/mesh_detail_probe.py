"""Probe the mesh shapes for anything a simple vertex capture would miss."""
import json
import os
import sys

import maya.standalone
maya.standalone.initialize(name='python')
import maya.cmds as cmds
import maya.api.OpenMaya as om

SCENE = sys.argv[1]
OUT = sys.argv[2]
GROUPS = ['|CHARACTER_RIG_GRP|SKELETON_GRP',
          '|CHARACTER_RIG_GRP|SYSTEM_GRP',
          '|CHARACTER_RIG_GRP|CONTROLS_GRP']


def main():
    cmds.file(SCENE, open=True, force=True, prompt=False)
    shapes = []
    for group in GROUPS:
        if not cmds.objExists(group):
            continue
        for node in cmds.listRelatives(group, allDescendents=True, fullPath=True, type='transform') or []:
            for shape in cmds.listRelatives(node, shapes=True, fullPath=True,
                                            noIntermediate=True, type='mesh') or []:
                shapes.append(shape)
    rows = []
    errors = []
    for shape in shapes:
        try:
            selection = om.MSelectionList()
            selection.add(shape)
            fn = om.MFnMesh(selection.getDagPath(0))
            rows.append({
                'shape': shape,
                'uv_sets': list(fn.getUVSetNames()),
                'color_sets': list(fn.getColorSetNames()),
                'locked_normals': any(fn.isNormalLocked(i) for i in range(fn.numPolygons)),
                'num_vertices': fn.numVertices,
                'num_polygons': fn.numPolygons,
                'num_uvs': fn.numUVs(),
                'display_smooth': cmds.getAttr(shape + '.displaySmoothMesh')
                if cmds.objExists(shape + '.displaySmoothMesh') else None,
            })
        except Exception as error:
            errors.append({'shape': shape, 'error': str(error)})
    summary = {
        'count': len(rows),
        'errors': len(errors),
        'locked_normals': sum(1 for r in rows if r['locked_normals']),
        'color_sets': sum(1 for r in rows if r['color_sets']),
        'uv_sets': sorted({tuple(r['uv_sets']) for r in rows}),
        'num_uvs': sorted({r['num_uvs'] for r in rows}),
        'display_smooth': sorted({str(r['display_smooth']) for r in rows}),
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as stream:
        json.dump({'summary': summary, 'errors': errors[:5], 'rows': rows[:3]},
                  stream, ensure_ascii=False, indent=2)
    print('MESH DETAIL', json.dumps(summary, ensure_ascii=False))
    for item in errors[:5]:
        print('ERROR', item)


if __name__ == '__main__':
    main()
