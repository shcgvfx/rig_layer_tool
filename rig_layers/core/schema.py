"""Layer and row data model with JSON serialisation.

A layer is a declarative recipe, not a scene snapshot: every row points at a
node through a :class:`Ref` that is resolved again at apply time.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

FORMAT_MANIFEST = 'rig_layers_manifest'
FORMAT_LAYER = 'rig_layer'
VERSION = 1

KINDS = ('joint', 'transform', 'controller', 'locator', 'constraint',
         'ik_handle', 'connection', 'driven_key', 'mesh', 'utility', 'skin',
         'channels')

# Kinds that are no longer captured. They stay readable so a layer file written
# before they were dropped still loads, and the dialog reports and drops those
# rows on import instead of refusing the whole file.
LEGACY_KINDS = ('mesh', 'skin')

# Kinds that create nothing: they only read the state of a node another row
# owns. A layer holding such rows must never be treated as the layer that
# creates that node, or everything that points at the node would be ordered
# before it and the state row would run first.
STATE_ONLY_KINDS = ('channels',)

PENDING = 'pending'
OK = 'ok'
MISSING = 'missing'
AMBIGUOUS = 'ambiguous'
BLOCKED = 'blocked'
DEPENDENCY_MISSING = 'dependency_missing'
UNSUPPORTED = 'unsupported'
POSE_CHANGED = 'pose_changed'

APPLYABLE = (OK,)

# Tabs are views over layer sets, not separate schemas. Each tab is one layer
# of its own now, so the kind sets are no longer cumulative: tab 4 holds IK
# handles only, not everything the earlier tabs hold. The last tab also carries
# the auxiliary layers (connection, utility, channels) because those apply
# last of all.
TAB_KINDS = {
    1: ('joint', 'transform'),
    2: ('joint', 'transform', 'controller'),
    3: ('locator',),
    4: ('ik_handle',),
    5: ('constraint',),
    6: ('driven_key', 'connection', 'utility', 'channels', 'mesh', 'skin'),
}

# The tab one kind belongs to. A layer that mixes kinds lands on the last tab
# its kinds need, so an old cumulative layer still has a home.
KIND_TAB = {
    'joint': 1, 'transform': 1,
    'controller': 2,
    'locator': 3,
    'ik_handle': 4,
    'constraint': 5,
    'driven_key': 6, 'connection': 6, 'utility': 6, 'channels': 6,
    'mesh': 6, 'skin': 6,
}

# Kinds applied after plain nodes, in this order, inside one layer. A utility
# node has to exist before the connection or constraint weight that reads it,
# and a skin cluster before the driven keys that ride on its geometry. The
# channel state comes last: it locks plugs, and a lock would block every row
# that still has to write to them.
APPLY_ORDER = ('joint', 'transform', 'controller', 'locator', 'mesh', 'utility',
               'ik_handle', 'constraint', 'skin', 'connection', 'driven_key',
               'channels')


class SchemaError(ValueError):
    """Raised for malformed or unsupported layer data."""


@dataclass
class Ref:
    """A node reference that survives hierarchy and namespace changes."""

    root: str
    name: str
    type: str
    rel: str = ''

    def to_dict(self) -> Dict[str, Any]:
        return {'root': self.root, 'name': self.name, 'type': self.type, 'rel': self.rel}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'Ref':
        if not isinstance(data, dict):
            raise SchemaError('ref must be an object')
        for key in ('root', 'name', 'type'):
            if not isinstance(data.get(key), str) or not data.get(key):
                raise SchemaError('ref.{} must be a non-empty string'.format(key))
        return cls(root=data['root'], name=data['name'], type=data['type'],
                   rel=str(data.get('rel') or ''))


@dataclass
class Row:
    """One reversible unit of rig data."""

    id: str
    kind: str
    ref: Optional[Ref] = None
    parent: Optional[str] = None
    structure: Dict[str, Any] = field(default_factory=dict)
    values: Dict[str, Any] = field(default_factory=dict)
    source: Dict[str, Any] = field(default_factory=dict)
    # Transient state. Never serialised.
    status: str = PENDING
    reason: str = ''
    use: bool = True
    # A row that comes back from a layer file has to restore the values it
    # stored. The flag is transient, so it is never written, and a default of
    # False made every Apply through the dialog create the nodes without their
    # transforms: the rig came back collapsed at the origin. Untick Pose in the
    # dialog to keep the values the scene already has.
    pose: bool = True
    path: str = ''

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {'id': self.id, 'kind': self.kind}
        if self.ref is not None:
            data['ref'] = self.ref.to_dict()
        if self.parent:
            data['parent'] = self.parent
        if self.structure:
            data['structure'] = self.structure
        if self.values:
            data['values'] = self.values
        if self.source:
            data['source'] = self.source
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'Row':
        if not isinstance(data, dict):
            raise SchemaError('row must be an object')
        row_id = data.get('id')
        kind = data.get('kind')
        if not isinstance(row_id, str) or not row_id:
            raise SchemaError('row.id must be a non-empty string')
        if kind not in KINDS:
            raise SchemaError('row.kind unsupported: {}'.format(kind))
        ref = Ref.from_dict(data['ref']) if data.get('ref') is not None else None
        for key in ('structure', 'values', 'source'):
            if key in data and not isinstance(data[key], dict):
                raise SchemaError('row.{} must be an object'.format(key))
        parent = data.get('parent')
        if parent is not None and not isinstance(parent, str):
            raise SchemaError('row.parent must be a string or null')
        return cls(id=row_id, kind=kind, ref=ref, parent=parent,
                   structure=dict(data.get('structure') or {}),
                   values=dict(data.get('values') or {}),
                   source=dict(data.get('source') or {}))


@dataclass
class Layer:
    id: str
    tab: int = 1
    scope: str = ''
    requires: List[str] = field(default_factory=list)
    name_policy: Dict[str, Any] = field(default_factory=dict)
    rows: List[Row] = field(default_factory=list)
    file: str = ''
    note: str = ''
    # Root key -> scene path this layer was captured with. A layer stores paths
    # relative to a root, so without this mapping every row is blocked on import
    # with 'unknown root key'.
    roots: Dict[str, str] = field(default_factory=dict)
    # The kinds the capture asked for. A file written before this was recorded
    # can be missing whole kinds, which is invisible until Apply loses rows.
    kinds_requested: List[str] = field(default_factory=list)

    def row_by_id(self, row_id: str) -> Optional[Row]:
        for row in self.rows:
            if row.id == row_id:
                return row
        return None

    def kinds(self) -> List[str]:
        seen: List[str] = []
        for row in self.rows:
            if row.kind not in seen:
                seen.append(row.kind)
        return seen

    def to_dict(self) -> Dict[str, Any]:
        data = {'format': FORMAT_LAYER, 'version': VERSION, 'id': self.id,
                'tab': self.tab, 'scope': self.scope, 'requires': list(self.requires),
                'name_policy': self.name_policy, 'note': self.note,
                'roots': dict(self.roots),
                'rows': [row.to_dict() for row in self.rows]}
        if self.kinds_requested:
            data['kinds_requested'] = list(self.kinds_requested)
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'Layer':
        if not isinstance(data, dict):
            raise SchemaError('layer must be an object')
        if data.get('format') != FORMAT_LAYER:
            raise SchemaError('not a {} document'.format(FORMAT_LAYER))
        if data.get('version') != VERSION:
            raise SchemaError('unsupported layer version: {}'.format(data.get('version')))
        layer_id = data.get('id')
        if not isinstance(layer_id, str) or not layer_id:
            raise SchemaError('layer.id must be a non-empty string')
        tab = data.get('tab', 1)
        if not isinstance(tab, int) or tab not in TAB_KINDS:
            raise SchemaError('layer.tab must be one of {}'.format(sorted(TAB_KINDS)))
        requires = data.get('requires') or []
        if not isinstance(requires, list) or any(not isinstance(item, str) for item in requires):
            raise SchemaError('layer.requires must be a list of strings')
        rows_data = data.get('rows')
        if not isinstance(rows_data, list):
            raise SchemaError('layer.rows must be a list')
        roots_data = data.get('roots') or {}
        if not isinstance(roots_data, dict):
            raise SchemaError('layer.roots must be an object')
        roots: Dict[str, str] = {}
        for key, value in roots_data.items():
            if (not isinstance(key, str) or not key
                    or not isinstance(value, str) or not value):
                raise SchemaError('layer.roots must map non-empty strings to '
                                  'non-empty strings')
            roots[key] = value
        requested = data.get('kinds_requested') or []
        if not isinstance(requested, list) or any(
                not isinstance(item, str) for item in requested):
            raise SchemaError('layer.kinds_requested must be a list of strings')
        layer = cls(id=layer_id, tab=tab, scope=str(data.get('scope') or ''),
                    requires=list(requires),
                    name_policy=dict(data.get('name_policy') or {}),
                    rows=[Row.from_dict(item) for item in rows_data],
                    note=str(data.get('note') or ''), roots=roots,
                    kinds_requested=list(requested))
        validate_layer(layer)
        return layer


@dataclass
class Manifest:
    rig: Dict[str, Any] = field(default_factory=dict)
    profile: str = ''
    roots: Dict[str, str] = field(default_factory=dict)
    layers: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {'format': FORMAT_MANIFEST, 'version': VERSION, 'rig': self.rig,
                'profile': self.profile, 'roots': self.roots, 'layers': self.layers}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'Manifest':
        if not isinstance(data, dict):
            raise SchemaError('manifest must be an object')
        if data.get('format') != FORMAT_MANIFEST:
            raise SchemaError('not a {} document'.format(FORMAT_MANIFEST))
        if data.get('version') != VERSION:
            raise SchemaError('unsupported manifest version: {}'.format(data.get('version')))
        layers = data.get('layers')
        if not isinstance(layers, list):
            raise SchemaError('manifest.layers must be a list')
        roots = data.get('roots') or {}
        if not isinstance(roots, dict):
            raise SchemaError('manifest.roots must be an object')
        return cls(rig=dict(data.get('rig') or {}), profile=str(data.get('profile') or ''),
                   roots={str(key): str(value) for key, value in roots.items()},
                   layers=[dict(item) for item in layers])


def row_to_dict(row: Row) -> Dict[str, Any]:
    return row.to_dict()


def row_from_dict(data: Dict[str, Any]) -> Row:
    return Row.from_dict(data)


def layer_to_dict(layer: Layer) -> Dict[str, Any]:
    return layer.to_dict()


def layer_from_dict(data: Dict[str, Any]) -> Layer:
    return Layer.from_dict(data)


def layer_summary(layer: Layer) -> Dict[str, Any]:
    return {'id': layer.id, 'file': layer.file, 'tab': layer.tab, 'scope': layer.scope,
            'requires': list(layer.requires), 'rows': len(layer.rows),
            'kinds': layer.kinds()}


def validate_layer(layer: Layer) -> None:
    """Raise SchemaError when a layer cannot be applied safely."""
    seen: Dict[str, str] = {}
    for row in layer.rows:
        if row.id in seen:
            raise SchemaError('duplicate row id: {}'.format(row.id))
        seen[row.id] = row.kind
        if row.kind not in KINDS:
            raise SchemaError('unsupported kind: {}'.format(row.kind))
        if row.kind in ('joint', 'transform', 'controller', 'locator', 'mesh',
                         'channels') and row.ref is None:
            raise SchemaError('{} row needs a ref: {}'.format(row.kind, row.id))
        if row.kind == 'connection':
            for end in ('source', 'destination'):
                plug = row.structure.get(end)
                if not isinstance(plug, dict) or 'ref' not in plug or 'attr' not in plug:
                    raise SchemaError('connection row needs {}.ref and {}.attr: {}'.format(
                        end, end, row.id))
        if row.kind == 'driven_key':
            for end in ('driver', 'driven'):
                plug = row.structure.get(end)
                if not isinstance(plug, dict) or 'ref' not in plug or 'attr' not in plug:
                    raise SchemaError('driven_key row needs {}.ref and {}.attr: {}'.format(
                        end, end, row.id))
        if row.kind == 'utility':
            structure = row.structure
            if not isinstance(structure.get('path'), str) or not structure.get('path'):
                raise SchemaError('utility row needs structure.path: {}'.format(row.id))
            if not isinstance(structure.get('type'), str) or not structure.get('type'):
                raise SchemaError('utility row needs structure.type: {}'.format(row.id))
        if row.kind == 'skin':
            structure = row.structure
            if not isinstance(structure.get('geometry'), dict):
                raise SchemaError('skin row needs structure.geometry: {}'.format(row.id))
            if not isinstance(structure.get('influences'), list):
                raise SchemaError('skin row needs structure.influences: {}'.format(row.id))
    for row in layer.rows:
        if row.parent and row.parent not in seen:
            raise SchemaError('row {} references unknown parent {}'.format(row.id, row.parent))
    for required in layer.requires:
        if required == layer.id:
            raise SchemaError('layer {} requires itself'.format(layer.id))


def referenced_root_keys(layer: Layer) -> List[str]:
    """Root keys a layer's rows point at, in first seen order.

    A layer stores paths relative to a root, so applying it needs the root key to
    scene path mapping again. Only the keys the rows really use are reported, so
    importing a layer never drags unrelated roots into the roots table.
    """
    found: List[str] = []

    def add(value: Any) -> None:
        if isinstance(value, str) and value and value not in found:
            found.append(value)

    def walk(data: Any) -> None:
        if isinstance(data, dict):
            if 'root' in data:
                add(data.get('root'))
            for item in data.values():
                walk(item)
        elif isinstance(data, (list, tuple)):
            for item in data:
                walk(item)

    add(layer.scope)
    for row in layer.rows:
        if row.ref is not None:
            add(row.ref.root)
        walk(row.structure)
        walk(row.source)
    return found


def tab_for_kinds(kinds) -> int:
    """The tab a layer with these kinds is listed under.

    Tabs are separate layers now, so this is not "the smallest tab that covers
    every kind" any more: it is the last tab the kinds need, which keeps a
    mixed layer (an old cumulative export, for instance) on one tab instead of
    splitting it.
    """
    tabs = {KIND_TAB.get(kind, max(TAB_KINDS)) for kind in kinds}
    return max(tabs) if tabs else 1
