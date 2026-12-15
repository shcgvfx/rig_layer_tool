"""Selection registration bookkeeping, kept free of Qt and Maya.

Register selection builds layer ids and root rows from the Outliner selection.
Unregister has to undo exactly that and nothing else, so the rules live here
where they can be tested without Maya and without PySide6.

Nothing in this module touches the scene or the exported JSON files.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Sequence, Tuple

SELECTION_PREFIX = 'S'
CHANNELS_SUFFIX = 'channels'
CONNECTIONS_SUFFIX = 'connections'
UTILITY_SUFFIX = 'utility'
# The auxiliary layers are listed on the last tab, and their ids sort after the
# per-tab layers of the same root, so they are the tail of a set.
AUX_TAB = 6


def selection_layer_id(tab: int, root_key: str) -> str:
    """Layer id Register selection uses for one tab of one root."""
    return '{}{}_{}'.format(SELECTION_PREFIX, tab, root_key)


def aux_layer_id(root_key: str, suffix: str) -> str:
    """Layer id Register selection uses for an auxiliary layer of one root."""
    return '{}{}_{}_{}'.format(SELECTION_PREFIX, AUX_TAB, root_key, suffix)


def channels_layer_id(root_key: str) -> str:
    """Layer id Register selection uses for the channel state of one root."""
    return aux_layer_id(root_key, CHANNELS_SUFFIX)


def connections_layer_id(root_key: str) -> str:
    """Layer id Register selection uses for the attribute connections of one root."""
    return aux_layer_id(root_key, CONNECTIONS_SUFFIX)


def utility_layer_id(root_key: str) -> str:
    """Layer id Register selection uses for the utility nodes of one root."""
    return aux_layer_id(root_key, UTILITY_SUFFIX)


def _ref_matches(path: str, ref: Dict[str, Any]) -> bool:
    """True when a stored ref points at the selected scene path.

    A layer stores paths relative to its root, so the root path is not needed:
    the stored relative path only has to be the tail of the selected path. That
    keeps unregister working after the root row was removed.
    """
    if not path or not ref:
        return False
    rel = str(ref.get('rel') or '')
    if rel:
        parts = [item.rsplit(':', 1)[-1] for item in path.split('|') if item]
        rel_parts = [item.rsplit(':', 1)[-1] for item in rel.split('|') if item]
        return (bool(rel_parts) and len(rel_parts) <= len(parts)
                and parts[-len(rel_parts):] == rel_parts)
    leaf = path.rsplit('|', 1)[-1].rsplit(':', 1)[-1]
    return str(ref.get('name') or '') == leaf


def _layer_matches(layer, paths: Sequence[str]) -> bool:
    for row in layer.rows:
        ref = row.ref
        data = ref.to_dict() if hasattr(ref, 'to_dict') else dict(ref or {})
        for path in paths:
            if _ref_matches(path, data):
                return True
    return False


def unregister(layers: Sequence[Any], registered: Dict[str, str],
               paths: Iterable[str], auto_roots: Iterable[str]
               ) -> Tuple[List[Any], List[str], List[str]]:
    """Undo a selection registration for the given scene paths.

    layers: every layer currently held by the dialog.
    registered: layer id -> root key, for the layers Register selection created.
    paths: the current Outliner selection.
    auto_roots: root keys Register selection added by itself.

    Returns (kept_layers, removed_ids, dropped_roots).

    Only layers Register selection created are removed, and only when one of
    their rows points at a selected path. The roots table is not consulted, so
    unregister still works after its root row was removed. A root row is dropped
    only when Register selection added it and no remaining layer uses it, so
    imported layers and hand added roots are never touched.
    """
    selected = list(paths)
    removed = [layer.id for layer in layers
               if registered.get(layer.id) and _layer_matches(layer, selected)]
    removed_set = set(removed)
    kept = [layer for layer in layers if layer.id not in removed_set]
    used = {layer.scope for layer in kept}
    touched = {registered[layer_id] for layer_id in removed}
    dropped = [key for key in sorted(touched)
               if key in set(auto_roots) and key not in used]
    return kept, removed, dropped


def plan_import_roots(layer, available: Dict[str, str], existing: Dict[str, str]
                      ) -> Tuple[List[Tuple[str, str]], List[Tuple[str, str, str]], List[str]]:
    """Decide which root rows an imported layer needs.

    available: root key -> scene path, from the layer file or from the manifest
    beside it.
    existing: the roots table as it is now.

    Returns (add, conflicts, unknown). Only the keys the layer's rows reference
    are considered, an existing row is never overwritten, and a key with no known
    path is reported so the dialog can ask for it by hand.
    """
    from ..core.schema import referenced_root_keys

    add: List[Tuple[str, str]] = []
    conflicts: List[Tuple[str, str, str]] = []
    unknown: List[str] = []
    for key in referenced_root_keys(layer):
        path = available.get(key)
        if not path:
            unknown.append(key)
            continue
        current = existing.get(key)
        if not current:
            add.append((key, path))
        elif current != path:
            conflicts.append((key, current, path))
    return add, conflicts, unknown


def unique_root_key(path: str, roots: Dict[str, str]) -> str:
    """Root key derived from a node name, made unique against existing keys."""
    base = path.rsplit('|', 1)[-1].rsplit(':', 1)[-1]
    base = ''.join(char if char.isalnum() or char == '_' else '_' for char in base)
    base = base or 'selection'
    key, index = base, 2
    while key in roots:
        key = '{}{}'.format(base, index)
        index += 1
    return key
