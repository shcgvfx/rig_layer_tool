"""Apply layers to the scene with a journalled, reversible transaction."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from . import kinds
from .journal import Journal
from .kinds import Context
from .schema import (APPLY_ORDER, BLOCKED, DEPENDENCY_MISSING, Layer, OK, Row,
                     STATE_ONLY_KINDS)

TRANSACTION = 'Apply rig layers'


@dataclass
class ApplyReport:
    applied: List[str] = field(default_factory=list)
    skipped: List[Dict[str, str]] = field(default_factory=list)
    journal_path: str = ''
    backup_path: str = ''
    layer_ids: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    def to_text(self) -> str:
        lines = ['applied {} row(s) from layer(s) {}'.format(
            len(self.applied), ', '.join(self.layer_ids) or '-')]
        if self.journal_path:
            lines.append('journal: ' + self.journal_path)
        if self.backup_path:
            lines.append('scene backup: ' + self.backup_path)
        for note in self.notes:
            lines.append('note: ' + note)
        for item in self.skipped:
            lines.append('skipped {} [{}] {}'.format(item['id'], item['status'],
                                                     item['reason']))
        return '\n'.join(lines)


def _collect_ref_keys(data: Any, found: List[Tuple[str, str]]) -> List[Tuple[str, str]]:
    if isinstance(data, dict):
        if isinstance(data.get('root'), str) and data.get('root'):
            found.append((data['root'], str(data.get('rel') or data.get('name') or '')))
        if isinstance(data.get('path'), str) and data.get('path'):
            # A node outside every root is stored by absolute path. A utility
            # row creates it, so the rows that read it have to wait for it.
            found.append(('path', data['path']))
        for value in data.values():
            _collect_ref_keys(value, found)
    elif isinstance(data, (list, tuple)):
        for value in data:
            _collect_ref_keys(value, found)
    return found


def layer_dependencies(layers: Sequence[Layer]) -> Dict[str, set]:
    """Layer id -> ids of the layers it has to be applied after.

    ``requires`` is not the only edge: a row also points at nodes that another
    layer creates, and those nodes have to exist first. A layer that references
    a controller from a later tab would otherwise lose every one of those rows.
    """
    index: Dict[Tuple[str, str], set] = {}
    for layer in layers:
        for row in layer.rows:
            if row.kind in STATE_ONLY_KINDS:
                # This row creates nothing, so it must never become the layer
                # a node waits for. Indexing it would order the channel state
                # before the pose rows, and its locks would block them.
                continue
            if row.ref is not None:
                index.setdefault((row.ref.root, row.ref.rel or row.ref.name),
                                 set()).add(layer.id)
            path = row.structure.get('path') if isinstance(row.structure, dict) else None
            if isinstance(path, str) and path:
                index.setdefault(('path', path), set()).add(layer.id)
    ids = {layer.id for layer in layers}
    deps: Dict[str, set] = {layer.id: set() for layer in layers}
    for layer in layers:
        for required in layer.requires:
            if required in ids and required != layer.id:
                deps[layer.id].add(required)
        for row in layer.rows:
            for key in _collect_ref_keys(row.structure, []):
                for other in index.get(key, ()):
                    if other != layer.id:
                        deps[layer.id].add(other)
    return deps


def _adds_relations_only(layer: Layer) -> bool:
    """True when a layer only adds relations to nodes other layers build.

    A layer holding nothing but constraints has to be applied after the layer
    that builds the IK handles, and a layer that carries the channel state has
    to come last of all because it locks plugs. Neither creates a node the
    other waits for, and a constraint names its destination, so the reference
    edges point both ways and the order cannot come from them.
    """
    kinds = {row.kind for row in layer.rows}
    return bool(kinds) and kinds <= ({'constraint'} | set(STATE_ONLY_KINDS))


def order_layers(layers: Sequence[Layer]) -> List[Layer]:
    """Layers in an order that can be applied: requirements and references first.

    The input order is kept wherever nothing forces a change, so the dialog's
    tab order still decides between independent layers. A layer that only adds
    relations is pushed behind the layers it reads, because the reference edges
    between them run in both directions and cannot order them.
    """
    deps = layer_dependencies(layers)
    ordered: List[Layer] = []
    done: set = set()
    remaining = list(layers)
    while remaining:
        ready = [layer for layer in remaining if deps[layer.id] <= done]
        if not ready:
            # A reference cycle cannot be ordered. Take the first layer that is
            # not relation-only, so a layer that only reads the nodes the
            # others build still waits for them. When every remaining layer is
            # relation-only the input order decides.
            ready = [layer for layer in remaining
                     if not _adds_relations_only(layer)][:1]
            if not ready:
                ready = [remaining[0]]
        # A stable sort: layers of the same rank keep the order they came in.
        ready.sort(key=lambda layer: _adds_relations_only(layer))
        taken = {layer.id for layer in ready}
        ordered.extend(ready)
        done |= taken
        remaining = [layer for layer in remaining if layer.id not in taken]
    return ordered


def _created_keys(row: Row) -> List[Tuple[str, str]]:
    """The ref keys a row creates: the ones layer_dependencies indexes."""
    keys: List[Tuple[str, str]] = []
    if row.kind in STATE_ONLY_KINDS:
        return keys
    if row.ref is not None:
        keys.append((row.ref.root, row.ref.rel or row.ref.name))
    path = row.structure.get('path') if isinstance(row.structure, dict) else None
    if isinstance(path, str) and path:
        keys.append(('path', path))
    return keys


def external_refs(layers: Sequence[Layer],
                  subset: Sequence[Layer]) -> Dict[str, Dict[str, int]]:
    """Rows of ``subset`` that point at nodes a layer outside ``subset`` creates.

    Returns ``{layer_id: {other_layer_id: row_count}}``. A row is counted once
    per layer it depends on, however many of its refs point into that layer.

    Applying one tab on its own leaves these rows pointing at nodes that are
    not in the run. With "Create missing parent groups" on, Apply builds the
    missing parent as an empty transform and the other layer fills it in later;
    with the option off those rows come back as skipped. Either way the dialog
    says so before anything is applied.
    """
    index: Dict[Tuple[str, str], set] = {}
    for layer in layers:
        for row in layer.rows:
            for key in _created_keys(row):
                index.setdefault(key, set()).add(layer.id)
    inside = {layer.id for layer in subset}
    result: Dict[str, Dict[str, int]] = {}
    for layer in subset:
        counts: Dict[str, int] = {}
        for row in layer.rows:
            owners: set = set()
            for key in _collect_ref_keys(row.structure, []):
                owners |= {item for item in index.get(key, ()) if item not in inside}
            for owner in owners:
                counts[owner] = counts.get(owner, 0) + 1
        if counts:
            result[layer.id] = counts
    return result


def plan_steps(layers: Sequence[Layer], subset: Optional[Sequence[Layer]] = None,
               done: Iterable[str] = ()) -> List[Dict[str, Any]]:
    """The steps a run would take, in apply order, without touching the scene.

    ``layers`` is everything the dialog holds and ``subset`` is what the run
    applies: every layer for a stepped run, one tab's layers for a tab apply.
    ``done`` lists layer ids an earlier step already applied.

    Each step reports the layers it has to come after, which of those are not
    part of this run, and how many of its rows point at nodes those outside
    layers create.
    """
    chosen = list(layers) if subset is None else list(subset)
    inside = {layer.id for layer in chosen}
    deps = layer_dependencies(list(layers))
    outside = external_refs(list(layers), chosen)
    finished = set(done)
    steps: List[Dict[str, Any]] = []
    for index, layer in enumerate(order_layers(chosen), 1):
        after = sorted(deps.get(layer.id, ()))
        # Two layers that point at each other cannot be ordered. order_layers
        # then keeps the input order, so the plan has to say that the order
        # between them is not forced.
        cycle = [other for other in after if layer.id in deps.get(other, ())]
        steps.append({'index': index, 'id': layer.id, 'tab': layer.tab,
                      'scope': layer.scope, 'rows': len(layer.rows),
                      'kinds': layer.kinds(), 'after': after, 'cycle': cycle,
                      'waiting_for': [item for item in after if item not in inside],
                      'outside_rows': outside.get(layer.id, {}),
                      'done': layer.id in finished})
    return steps


def _depth(row: Row) -> int:
    rel = row.ref.rel if row.ref else ''
    return rel.count('|') if rel else 0


def _base_order(rows: Sequence[Row]) -> List[Row]:
    rank = {kind: index for index, kind in enumerate(APPLY_ORDER)}
    return sorted(rows, key=lambda row: (rank.get(row.kind, len(APPLY_ORDER)), _depth(row),
                                         row.id))


def _order_by_refs(pairs: List[Tuple[Layer, Row]]) -> List[Tuple[Layer, Row]]:
    """Pairs in an order where every referenced node is created first.

    The edges come from every ref a row stores: the parent of a node, and for
    constraints, IK handles, connections and driven keys the nodes they point
    at. Kind, depth and id stay the tie breaker, so the result is deterministic.
    """
    present = {row.id for _layer, row in pairs}
    by_key: Dict[Tuple[str, str], List[str]] = {}
    for _layer, row in pairs:
        if row.kind in STATE_ONLY_KINDS:
            # Nothing to wait for: the row only reads a node it never creates.
            continue
        if row.ref is not None:
            by_key.setdefault((row.ref.root, row.ref.rel or row.ref.name), []).append(row.id)
        path = row.structure.get('path') if isinstance(row.structure, dict) else None
        if isinstance(path, str) and path:
            by_key.setdefault(('path', path), []).append(row.id)
    parents: Dict[str, set] = {}
    for _layer, row in pairs:
        found: set = set()
        if row.parent:
            found.add(row.parent)
        for key in _collect_ref_keys(row.structure, []):
            for candidate in by_key.get(key, []):
                if candidate != row.id:
                    found.add(candidate)
        parents[row.id] = {item for item in found if item in present}
    def relation_only(row: Row) -> bool:
        # The same rule the layer order uses, applied to one row. A constraint
        # row and a channel state row read nodes the other rows build, and a
        # reference cycle between them cannot order them.
        return row.kind == 'constraint' or row.kind in STATE_ONLY_KINDS

    ordered: List[Tuple[Layer, Row]] = []
    done: set = set()
    remaining = list(pairs)
    while remaining:
        ready = [pair for pair in remaining if parents[pair[1].id] <= done]
        if not ready:
            # A reference cycle cannot be ordered. Take the first row that is
            # not relation-only, so a row that only reads the nodes the others
            # build still waits for them.
            ready = [pair for pair in remaining
                     if not relation_only(pair[1])][:1]
            if not ready:
                ready = [remaining[0]]
        # A stable sort: rows of the same rank keep the base order.
        ready.sort(key=lambda pair: relation_only(pair[1]))
        taken = {pair[1].id for pair in ready}
        ordered.extend(ready)
        done |= taken
        remaining = [pair for pair in remaining if pair[1].id not in taken]
    # A state row creates nothing and only reads a node another row owns, so it
    # has no edge of its own and would otherwise slip ahead of a row still
    # waiting for its parent. It also locks plugs, so it has to land after every
    # row that still writes to one: a lock would block those rows instead of
    # letting them finish.
    state = [pair for pair in ordered if pair[1].kind in STATE_ONLY_KINDS]
    rest = [pair for pair in ordered if pair[1].kind not in STATE_ONLY_KINDS]
    return rest + state


def order_rows(layer: Layer, row_ids: Optional[Iterable[str]] = None) -> List[Row]:
    """Rows of one layer in an order that can be applied.

    Kind order alone is not enough: a joint whose parent is a transform group
    would be created before the group exists.
    """
    wanted = set(row_ids) if row_ids is not None else None
    rows = [row for row in layer.rows if wanted is None or row.id in wanted]
    return [row for _layer, row in _order_by_refs([(layer, row) for row in _base_order(rows)])]


def order_run(layers: Sequence[Layer],
              row_ids: Optional[Iterable[str]] = None) -> List[Tuple[Layer, Row]]:
    """Every row of a run in one order, across layers.

    Two layers can need each other: a controller layer creates the parents of
    the joints in a node layer, while those joints are the parents of the
    controllers. Ordering layer by layer would lose one side, so the whole run
    is ordered row by row.
    """
    wanted = set(row_ids) if row_ids is not None else None
    pairs: List[Tuple[Layer, Row]] = []
    for layer in order_layers(layers):
        rows = [row for row in layer.rows if wanted is None or row.id in wanted]
        pairs.extend((layer, row) for row in _base_order(rows))
    return _order_by_refs(pairs)


def pending_ref_keys(layers: Sequence[Layer],
                     row_ids: Optional[Iterable[str]] = None) -> set:
    """Ref keys of every row a run will create, across all of its layers.

    A status pass uses this to tell "the parent does not exist" apart from
    "the parent is created earlier in this same run", so importing into an
    empty scene does not report every row as not applicable.
    """
    wanted = set(row_ids) if row_ids is not None else None
    keys: set = set()
    for layer in layers:
        for row in layer.rows:
            if wanted is not None and row.id not in wanted:
                continue
            if row.ref is not None:
                keys.add((row.ref.root, row.ref.rel or row.ref.name))
            path = row.structure.get('path') if isinstance(row.structure, dict) else None
            if isinstance(path, str) and path:
                keys.add(('path', path))
    return keys


def make_context(scene, resolver, layer: Layer, journal=None,
                 options: Optional[Dict[str, Any]] = None,
                 pending: Optional[Iterable[str]] = None,
                 pending_refs: Optional[Iterable] = None,
                 status_pass: bool = False) -> Context:
    root_key = layer.scope if layer.scope in resolver.roots else ''
    if not root_key and resolver.roots:
        root_key = sorted(resolver.roots)[0]
    return Context(scene=scene, resolver=resolver, layer_id=layer.id, root_key=root_key,
                   journal=journal, options=dict(options or {}),
                   pending=set(pending or ()), pending_refs=set(pending_refs or ()),
                   status_pass=status_pass)


def resolve_statuses(scene, layers: Sequence[Layer], resolver,
                     row_ids: Optional[Iterable[str]] = None,
                     options: Optional[Dict[str, Any]] = None) -> Dict[str, Dict[str, str]]:
    """Compute row statuses without touching the scene."""
    wanted = set(row_ids) if row_ids is not None else None
    layer_ids = {layer.id for layer in layers}
    ref_keys = pending_ref_keys(layers, wanted)
    statuses: Dict[str, Dict[str, str]] = {}
    for layer in order_layers(layers):
        missing = [item for item in layer.requires if item not in layer_ids]
        rows = order_rows(layer, wanted)
        pending = {row.id for row in rows}
        ctx = make_context(scene, resolver, layer, options=options, pending=pending,
                           pending_refs=ref_keys, status_pass=True)
        for row in rows:
            if missing:
                statuses[row.id] = {'status': DEPENDENCY_MISSING,
                                    'reason': 'requires layer(s): ' + ', '.join(missing)}
                continue
            try:
                status, reason = kinds.handler(row.kind).precheck(scene, row, ctx)
            except Exception as error:
                status, reason = BLOCKED, 'precheck failed: {}'.format(error)
            statuses[row.id] = {'status': status, 'reason': reason}
    return statuses


def flush_effector_renames(scene, journal) -> None:
    """Give the end effectors their stored names once every row has landed.

    Maya names an effector by creation order, so two handles can want each
    other's name. The rename therefore runs in two passes at the end of the
    run, inside the undo chunk, and is journalled so Revert can undo it.
    """
    flush = getattr(scene, 'flush_effector_renames', None)
    if flush is None:
        return
    for item in flush():
        journal.record({'op': 'rename', 'path': item['path'],
                        'before_name': item['before_name'],
                        'after_name': item['after_name']})


def apply_rows(scene, layers: Sequence[Layer], resolver,
               row_ids: Optional[Iterable[str]] = None,
               options: Optional[Dict[str, Any]] = None) -> ApplyReport:
    """Apply the selected rows. One undo chunk, journalled, fully reversible."""
    options = dict(options or {})
    wanted = set(row_ids) if row_ids is not None else None
    ordered = order_layers(layers)
    report = ApplyReport(layer_ids=[layer.id for layer in ordered])
    ref_keys = pending_ref_keys(ordered, wanted)
    journal_dir = options.get('journal_dir') or os.path.join(os.getcwd(), '.rig_layers')
    journal = Journal.start(journal_dir, '-'.join(layer.id for layer in ordered) or 'layers',
                            {'layers': [layer.id for layer in ordered],
                             'maya': options.get('maya_version', '')})
    report.journal_path = journal.path
    backup_path = options.get('backup_scene_path')
    if backup_path:
        scene.save_copy(backup_path)
        report.backup_path = backup_path
    plan = order_run(ordered, wanted)
    contexts: Dict[str, Context] = {}
    scene.begin_undo(TRANSACTION)
    try:
        for layer, row in plan:
            ctx = contexts.get(layer.id)
            if ctx is None:
                ctx = make_context(
                    scene, resolver, layer, journal=journal, options=options,
                    pending={item.id for owner, item in plan if owner.id == layer.id},
                    pending_refs=ref_keys)
                contexts[layer.id] = ctx
            status, reason = kinds.handler(row.kind).precheck(scene, row, ctx)
            if status != OK:
                report.skipped.append({'id': row.id, 'status': status,
                                       'reason': reason})
                continue
            if options.get('on_error', 'skip') == 'skip':
                # Default: a failing row is reported and skipped, so the rest of
                # the run still lands. One bad row used to throw away a whole
                # 520 row Apply.
                try:
                    kinds.handler(row.kind).apply(scene, row, ctx)
                    report.applied.append(row.id)
                except Exception as error:
                    report.skipped.append({'id': row.id, 'status': BLOCKED,
                                           'reason': 'apply failed: {}'.format(error)})
                continue
            # on_error='rollback': an apply failure aborts and rolls the whole
            # transaction back, so the scene is never left half applied.
            kinds.handler(row.kind).apply(scene, row, ctx)
            report.applied.append(row.id)
        flush_effector_renames(scene, journal)
        scene.end_undo()
    except Exception:
        scene.end_undo()
        scene.undo_last()
        journal.mark_reverted('rolled back by undo after a failure')
        raise
    finally:
        journal.close()
    report.notes = [note for ctx in contexts.values() for note in ctx.notes]
    return report
