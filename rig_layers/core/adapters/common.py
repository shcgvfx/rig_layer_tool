"""Shared conversion from constraint records to layer rows."""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from ..schema import Ref, Row


def _ref_for(path: str, roots: Dict[str, str], default_root: str) -> Dict[str, Any]:
    for key, root in roots.items():
        if path == root or path.startswith(root + '|'):
            return Ref(root=key, name=path.rsplit('|', 1)[-1].rsplit(':', 1)[-1],
                       type='', rel=path[len(root) + 1:] if path.startswith(root + '|')
                       else path).to_dict()
    return Ref(root=default_root, name=path.rsplit('|', 1)[-1].rsplit(':', 1)[-1],
               type='', rel=path).to_dict()


def _plug_spec(plug: str, roots: Dict[str, str], default_root: str) -> Optional[Dict[str, Any]]:
    if not plug or '.' not in plug:
        return None
    path, attr = plug.rsplit('.', 1)
    return {'ref': _ref_for(path, roots, default_root), 'attr': attr}


def convert_constraint_records(records: Iterable[Dict[str, Any]],
                               controllers: Iterable[Dict[str, Any]],
                               roots: Dict[str, str], layer_id: str,
                               default_root: str = 'skeleton', use: bool = True,
                               source: Optional[Dict[str, Any]] = None,
                               note: str = '') -> List[Row]:
    """Build constraint and controller rows from an existing constraint export.

    Node types are left empty because the source format does not record them;
    resolution falls back to the unique leaf name under the root.
    """
    rows: List[Row] = []
    provenance = dict(source or {})
    for record in records:
        destination = record.get('joint') or ''
        if not destination:
            continue
        targets = []
        for item in record.get('targets') or []:
            entry: Dict[str, Any] = {'ref': _ref_for(item.get('node', ''), roots,
                                                     default_root)}
            weight = item.get('weight')
            if isinstance(weight, dict):
                spec = _plug_spec(weight.get('source', ''), roots, default_root)
                if spec:
                    entry['weight_source'] = spec
            elif weight is not None:
                entry['weight'] = weight
            if item.get('offsets'):
                entry['offsets'] = item['offsets']
            targets.append(entry)
        ref = _ref_for(destination, roots, default_root)
        constraint_ref = Ref(root=ref['root'], name=str(record.get('name') or ''),
                             type=str(record.get('type') or ''), rel=ref['rel'])
        structure = {'type': record.get('type'), 'name': record.get('name'),
                     'destination': ref, 'targets': targets,
                     'axes': record.get('axes') or {},
                     'settings': record.get('settings') or {},
                     'offset_policy': record.get('offsetPolicy', 'stored')}
        rows.append(Row(id='constraint:{}:{}'.format(constraint_ref.root,
                                                     record.get('name') or ref['rel']),
                        kind='constraint', ref=constraint_ref, structure=structure,
                        source=provenance, use=use,
                        reason=note if not use else ''))
    for controller in controllers:
        path = controller.get('path') or ''
        if not path:
            continue
        ref = _ref_for(path, roots, default_root)
        structure = {'locks': {}, 'user_attrs': controller.get('attributes') or [],
                     'shapes': controller.get('curves') or []}
        values = {key: value for key, value in (controller.get('transforms') or {}).items()
                  if key in ('translate', 'rotate', 'scale', 'jointOrient')}
        rows.append(Row(id='controller:{}:{}'.format(ref['root'], ref['rel']),
                        kind='controller', ref=Ref(root=ref['root'], name=ref['name'],
                                                   type='transform', rel=ref['rel']),
                        structure=structure, values=values, source=provenance, use=use,
                        reason=note if not use else ''))
    return rows
