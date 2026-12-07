"""Structure and pose difference helpers. Read only."""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Sequence

from .schema import Row


def snapshot_matrices(scene, paths: Iterable[str]) -> Dict[str, List[float]]:
    result: Dict[str, List[float]] = {}
    for path in paths:
        if scene.exists(path):
            result[path] = list(scene.world_matrix(path))
    return result


def matrix_delta(before: Sequence[float], after: Sequence[float]) -> float:
    if not before or not after:
        return 0.0
    size = min(len(before), len(after))
    return max((abs(float(before[index]) - float(after[index]))
                for index in range(size)), default=0.0)


def pose_report(before: Dict[str, List[float]],
                after: Dict[str, List[float]]) -> List[Dict[str, Any]]:
    """Per node world matrix delta. Sorted by largest change first."""
    rows = []
    for path in sorted(set(before) | set(after)):
        delta = matrix_delta(before.get(path, []), after.get(path, []))
        rows.append({'path': path, 'delta': delta, 'changed': delta > 1e-9,
                     'missing_before': path not in before,
                     'missing_after': path not in after})
    rows.sort(key=lambda item: (-item['delta'], item['path']))
    return rows


def row_summary(row: Row) -> str:
    parts = [row.kind]
    if row.ref:
        parts.append('{} <{}>'.format(row.ref.name, row.ref.type))
    structure = row.structure or {}
    if row.kind == 'constraint':
        targets = structure.get('targets') or []
        parts.append('{} -> {}'.format(structure.get('type', '?'),
                                       ', '.join(str(item.get('ref', {}).get('name', '?'))
                                                 for item in targets)))
    elif row.kind == 'ik_handle':
        parts.append('{} {}'.format(structure.get('solver', '?'),
                                    structure.get('start', {}).get('name', '?')))
    elif row.kind in ('connection', 'driven_key'):
        for key in ('source', 'destination', 'driver', 'driven'):
            spec = structure.get(key)
            if spec:
                parts.append('{}={}.{}'.format(key, spec.get('ref', {}).get('name', '?'),
                                               spec.get('attr', '?')))
    if row.values:
        parts.append('values: ' + ', '.join(sorted(row.values)))
    return ' | '.join(parts)
