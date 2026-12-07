"""List the MFnMesh methods a mesh restore would rely on."""
import maya.standalone
maya.standalone.initialize(name='python')
import maya.api.OpenMaya as om

WANTED = ['create', 'getPoints', 'getVertices', 'getUVs', 'getAssignedUVs',
          'setUVs', 'assignUVs', 'getUVSetNames', 'setUVSetName',
          'getNormals', 'getNormalIds', 'getFaceVertexNormals', 'setNormals',
          'setFaceVertexNormals', 'lockVertexNormals', 'lockFaceNormals',
          'isNormalLocked', 'unlockVertexNormals', 'unlockFaceNormals',
          'getColorSetNames', 'updateSurface', 'numVertices', 'numPolygons']

for name in WANTED:
    print('METHOD', name, hasattr(om.MFnMesh, name))
print('DAGNODE', hasattr(om.MFnDagNode, 'fullPathName'), hasattr(om.MFnDagNode, 'setName'))
