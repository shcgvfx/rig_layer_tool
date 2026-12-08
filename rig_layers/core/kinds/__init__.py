"""Row kind handlers.

Each handler module exposes `precheck(scene, row, ctx)` and
`apply(scene, row, ctx)`, and optionally `capture(scene, path, ctx, kind)`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from ..identity import Resolution
from ..schema import MISSING, OK, Ref

REGISTRY: Dict[str, Any] = {}


def register(kind: str, module) -> None:
    REGISTRY[kind] = module


def handler(kind: str):
    module = REGISTRY.get(kind)
    if module is None:
        raise KeyError('no handler for kind: ' + kind)
    return module


def has_capture(kind: str) -> bool:
    return hasattr(REGISTRY.get(kind), 'capture')


@dataclass
class Context:
    """Shared state for one capture or apply run."""

    scene: Any
    resolver: Any
    profile: Dict[str, Any] = field(default_factory=dict)
    layer_id: str = ''
    root_key: str = ''
    journal: Any = None
    options: Dict[str, Any] = field(default_factory=dict)
    paths: Dict[str, str] = field(default_factory=dict)
    # Human readable remarks collected during a run, reported by Apply.
    notes: List[str] = field(default_factory=list)
    pending: Set[str] = field(default_factory=set)
    # Ref keys of every row this run will create, across all its layers.
    pending_refs: Set[Tuple[str, str]] = field(default_factory=set)
    # True only while statuses are computed. Apply resolves against the scene
    # as it is, so a parent that was never created blocks the row instead of
    # being assumed.
    status_pass: bool = False

    def row_id(self, kind: str, ref: Ref) -> str:
        return '{}:{}:{}'.format(kind, ref.root, ref.rel or ref.name)

    def remember(self, row_id: str, path: str) -> None:
        self.paths[row_id] = path

    def path_of(self, row_id: str) -> str:
        return self.paths.get(row_id, '')

    def _path_candidates(self, path: str):
        """The path itself, then its long form when a query returned a short name."""
        yield path
        try:
            full = self.scene.long(path)
        except Exception:
            return
        if full and full != path:
            yield full

    def ref_for(self, path: str) -> Ref:
        """Build a ref using whichever configured root contains the path.

        A query can hand back a short name (ikHandle startJoint, an ambiguous
        constraint target), so the path is canonicalised before it is matched
        against the roots. Without that the ref would fall back to the wrong
        root, or to an empty one that can never be applied.
        """
        for candidate in self._path_candidates(path):
            for key, root in self.resolver.roots.items():
                if candidate == root or candidate.startswith(root + '|'):
                    return self.resolver.make_ref(key, candidate)
        if self.root_key:
            return self.resolver.make_ref(self.root_key, path)
        return Ref(root='', name=path.rsplit('|', 1)[-1], type=self.scene.node_type(path),
                   rel=path)

    def contains(self, path: str) -> bool:
        """True when a configured root contains the path."""
        for root in self.resolver.roots.values():
            if path == root or path.startswith(root + '|'):
                return True
        return False

    def ref_spec(self, path: str) -> Dict[str, Any]:
        """Ref dict for a node, or a boundary path when it is outside every root.

        A root relative ref cannot express a node that sits outside every
        configured root, so such a node is stored as an absolute scene path that
        has to exist at apply time. A short name from a query is canonicalised
        first, so a node that really is inside a root keeps its portable ref.
        """
        for candidate in self._path_candidates(path):
            if self.contains(candidate):
                return self.ref_for(candidate).to_dict()
        return {'path': self.scene.long(path) or path}

    def resolve_ref(self, data) -> Any:
        ref = data if isinstance(data, Ref) else Ref.from_dict(data)
        return self.resolver.resolve(ref)

    def _spec_key(self, spec) -> Optional[Tuple[str, str]]:
        if not isinstance(spec, dict):
            return None
        inner = spec.get('ref') if isinstance(spec.get('ref'), dict) else spec
        if not isinstance(inner, dict):
            return None
        if inner.get('root'):
            return (str(inner.get('root')), str(inner.get('rel') or inner.get('name') or ''))
        if inner.get('path'):
            return ('path', str(inner['path']))
        return None

    def will_be_created(self, spec) -> bool:
        """True when a row in this run creates the node a spec points at."""
        key = self._spec_key(spec)
        return key is not None and key in self.pending_refs

    def resolve_node(self, spec) -> Any:
        """Resolve a captured node spec: a ref dict or a boundary {'path': ...}."""
        if isinstance(spec, dict) and spec.get('path'):
            path = spec['path']
            if not self.scene.exists(path):
                return Resolution(status=MISSING,
                                  reason='outside every root, and not in the scene: ' + path)
            # Resolve to the long form so an ambiguous short name cannot make
            # the apply step target the wrong node.
            return Resolution(path=self.scene.long(path) or path, status=OK)
        resolution = self.resolve_ref(spec)
        if (self.status_pass and resolution.status == MISSING
                and self.will_be_created(spec)):
            return Resolution(status=OK, reason='will be created in this run')
        return resolution

    def resolve_plug(self, spec: Dict[str, Any]):
        """Return (plug, status, reason) for a {'ref': ..., 'attr': ...} spec."""
        resolution = self.resolve_node(spec['ref'])
        if not resolution.ok:
            return '', resolution.status, resolution.reason
        if not resolution.path:
            return '', OK, 'will be created in this run'
        plug = resolution.path + '.' + str(spec.get('attr'))
        if not self.scene.has_attr(plug):
            return plug, MISSING, 'attribute not found: ' + plug
        return plug, OK, ''


from . import channels, nodes, rig, skin, utility  # noqa: E402  (registration needs Context first)

for _kind in nodes.NODE_KINDS:
    register(_kind, nodes)
for _kind in ('constraint', 'ik_handle', 'connection', 'driven_key'):
    register(_kind, rig)
register('utility', utility)
register('skin', skin)
register('channels', channels)
