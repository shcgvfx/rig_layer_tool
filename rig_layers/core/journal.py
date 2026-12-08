"""Append-only change journal with an exact revert.

Recovery is the point of this tool, so every mutation is written to disk
*before* the scene changes. A revert therefore works after a crash, after a
file reload, and after the undo stack is gone.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

OP_CREATE = 'create'
OP_ATTR = 'attr'
OP_CONNECT = 'connect'
OP_DISCONNECT = 'disconnect'
OP_REPARENT = 'reparent'
OP_RENAME = 'rename'
OP_ADD_ATTR = 'add_attr'
OP_LOCK = 'lock'
OP_NODE_STATE = 'node_state'

REVERTIBLE = (OP_CREATE, OP_ATTR, OP_ADD_ATTR, OP_CONNECT, OP_DISCONNECT,
              OP_REPARENT, OP_RENAME, OP_LOCK, OP_NODE_STATE)


class JournalError(RuntimeError):
    """Raised when a journal cannot be used safely."""


def _same(left: Any, right: Any) -> bool:
    if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)):
        if len(left) != len(right):
            return False
        return all(_same(a, b) for a, b in zip(left, right))
    if isinstance(left, float) or isinstance(right, float):
        try:
            return abs(float(left) - float(right)) <= 1e-9
        except (TypeError, ValueError):
            return False
    return left == right


@dataclass
class Journal:
    path: str
    header: Dict[str, Any] = field(default_factory=dict)
    ops: List[Dict[str, Any]] = field(default_factory=list)
    _handle: Any = None
    _created: set = field(default_factory=set)

    # ------------------------------------------------------------------ write
    @classmethod
    def start(cls, directory: str, name: str, meta: Optional[Dict[str, Any]] = None) -> 'Journal':
        os.makedirs(directory, exist_ok=True)
        stamp = time.strftime('%Y%m%d-%H%M%S')
        safe = ''.join(char if char.isalnum() or char in '-_' else '_' for char in name)
        base_name = '{}-{}'.format(stamp, safe or 'layers')
        path = os.path.join(directory, base_name + '.jsonl')
        counter = 1
        # Never reuse a path: an old journal or its reverted marker must not
        # be picked up by a new transaction in the same second.
        while os.path.exists(path) or os.path.exists(path + '.reverted'):
            path = os.path.join(directory, '{}-{}.jsonl'.format(base_name, counter))
            counter += 1
        journal = cls(path=path, header=dict(meta or {}))
        journal.header.setdefault('started', stamp)
        journal._handle = open(path, 'w', encoding='utf-8')
        journal._write({'op': 'header', 'data': journal.header})
        return journal

    def _write(self, payload: Dict[str, Any]) -> None:
        if self._handle is None:
            raise JournalError('journal is closed: ' + self.path)
        self._handle.write(json.dumps(payload, ensure_ascii=False) + '\n')
        self._handle.flush()
        try:
            os.fsync(self._handle.fileno())
        except (OSError, ValueError):
            pass

    def note_created(self, path: str) -> None:
        """Mark a node created in this transaction.

        Later attribute, connection and reparent changes on that node are
        covered by deleting it, so they are not journalled separately.
        """
        self._created.add(path)

    def is_created(self, path: str) -> bool:
        return path in self._created

    def record(self, op: Dict[str, Any]) -> None:
        if op.get('op') not in REVERTIBLE:
            raise JournalError('unknown journal op: {}'.format(op.get('op')))
        node = op.get('path') or op.get('plug', '').rsplit('.', 1)[0]
        if op['op'] != OP_CREATE and node in self._created:
            return
        self.ops.append(op)
        self._write(op)

    def close(self) -> None:
        if self._handle is not None:
            self._handle.close()
            self._handle = None

    def mark_reverted(self, reason: str = '') -> None:
        self.close()
        with open(self.path + '.reverted', 'w', encoding='utf-8') as handle:
            json.dump({'reverted': time.strftime('%Y-%m-%d %H:%M:%S'), 'reason': reason},
                      handle, ensure_ascii=False)

    # ------------------------------------------------------------------- read
    @property
    def reverted(self) -> bool:
        return os.path.exists(self.path + '.reverted')

    @classmethod
    def load(cls, path: str) -> 'Journal':
        if not os.path.exists(path):
            raise JournalError('journal not found: ' + path)
        journal = cls(path=path)
        with open(path, 'r', encoding='utf-8') as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                payload = json.loads(line)
                if payload.get('op') == 'header':
                    journal.header = payload.get('data') or {}
                elif payload.get('op') in REVERTIBLE:
                    journal.ops.append(payload)
        return journal

    @staticmethod
    def list_journals(directory: str) -> List[str]:
        if not os.path.isdir(directory):
            return []
        return sorted(os.path.join(directory, name) for name in os.listdir(directory)
                      if name.endswith('.jsonl'))


def _same_plug(scene, first: Any, second: Any) -> bool:
    """Compare two plugs the way the scene names them.

    maya answers a connection query with a short name while a journal stores
    the long path, so a plain compare reports a connection that is still there
    as missing and makes Revert refuse to run.
    """
    same = getattr(scene, 'same_plug', None)
    if same is not None:
        try:
            return bool(same(first, second))
        except Exception:
            return first == second
    return first == second


def verify(scene, journal: Journal) -> List[str]:
    """Report ops whose recorded 'after' state no longer matches the scene.

    A mismatch usually means the change was already undone by hand, so a
    revert would double apply. Revert refuses unless forced.
    """
    problems: List[str] = []
    for op in journal.ops:
        kind = op['op']
        try:
            if kind == OP_CREATE:
                if not scene.exists(op['path']):
                    problems.append('created node is gone: ' + op['path'])
            elif kind == OP_ATTR:
                if not scene.has_attr(op['plug']):
                    problems.append('attribute is gone: ' + op['plug'])
                elif not _same(scene.get_attr(op['plug']), op.get('after')):
                    problems.append('attribute changed since apply: ' + op['plug'])
            elif kind == OP_ADD_ATTR:
                if not scene.has_attr(op['path'] + '.' + op['attr']):
                    problems.append('added attribute is gone: {}.{}'.format(
                        op['path'], op['attr']))
            elif kind == OP_LOCK:
                if not scene.has_attr(op['plug']):
                    problems.append('attribute is gone: ' + op['plug'])
                elif not scene.is_locked(op['plug']):
                    problems.append('lock removed since apply: ' + op['plug'])
            elif kind == OP_NODE_STATE:
                plug = op['path'] + '.nodeState'
                if not scene.has_attr(plug):
                    problems.append('attribute is gone: ' + plug)
                elif int(scene.get_node_state(op['path'])) != int(op.get('after')):
                    problems.append('node state changed since apply: ' + op['path'])
            elif kind == OP_CONNECT:
                if not _same_plug(scene, scene.src_of(op['destination']), op['source']):
                    problems.append('connection missing: {} -> {}'.format(
                        op['source'], op['destination']))
            elif kind == OP_DISCONNECT:
                if _same_plug(scene, scene.src_of(op['destination']), op['source']):
                    problems.append('connection still present: {} -> {}'.format(
                        op['source'], op['destination']))
            elif kind == OP_REPARENT:
                if scene.parent(op['path']) != op.get('after'):
                    problems.append('parent changed since apply: ' + op['path'])
            elif kind == OP_RENAME:
                current = op['path'].rsplit('|', 1)[-1]
                if current != op.get('after_name'):
                    problems.append('name changed since apply: ' + op['path'])
        except Exception as error:  # scene query failure is itself a problem
            problems.append('{}: {}'.format(op.get('op'), error))
    return problems


def _invert(scene, op: Dict[str, Any]) -> None:
    kind = op['op']
    if kind == OP_CREATE:
        if scene.exists(op['path']):
            scene.delete([op['path']])
    elif kind == OP_ATTR:
        before = op.get('before')
        if before is None:
            raise JournalError('no recorded previous value for ' + op['plug'])
        scene.set_attr(op['plug'], before, type=op.get('before_type'))
    elif kind == OP_ADD_ATTR:
        plug = op['path'] + '.' + op['attr']
        if scene.has_attr(plug):
            scene.remove_attr(op['path'], op['attr'])
    elif kind == OP_LOCK:
        # Apply only ever locks, so the inverse is the one unlock this tool does:
        # undoing the lock it added itself.
        if scene.has_attr(op['plug']):
            scene.set_locked(op['plug'], False)
    elif kind == OP_NODE_STATE:
        # Releasing a constraint only turns its nodeState off, so the inverse
        # is putting the recorded state back. The node itself is never touched.
        if scene.has_attr(op['path'] + '.nodeState'):
            scene.set_node_state(op['path'], op.get('before'))
    elif kind == OP_CONNECT:
        if _same_plug(scene, scene.src_of(op['destination']), op['source']):
            scene.disconnect(op['source'], op['destination'])
    elif kind == OP_DISCONNECT:
        scene.connect(op['source'], op['destination'], force=False)
    elif kind == OP_REPARENT:
        if scene.exists(op['path']):
            scene.reparent(op['path'], op.get('before'))
    elif kind == OP_RENAME:
        if scene.exists(op['path']):
            scene.rename(op['path'], op['before_name'])


def revert(scene, path: str, force: bool = False) -> Dict[str, Any]:
    """Undo a journalled transaction exactly, in reverse order."""
    journal = Journal.load(path)
    if journal.reverted:
        raise JournalError('journal already reverted: ' + path)
    problems = verify(scene, journal)
    if problems and not force:
        raise JournalError('scene no longer matches the journal; pass force to revert '
                           'anyway. Problems: ' + '; '.join(problems[:5]))
    report: Dict[str, Any] = {'path': path, 'reverted': [], 'failed': [],
                             'problems': problems, 'forced': bool(force)}
    for op in reversed(journal.ops):
        try:
            _invert(scene, op)
            report['reverted'].append(op)
        except Exception as error:
            report['failed'].append({'op': op, 'error': str(error)})
    if not report['failed']:
        journal.mark_reverted('reverted by tool')
    return report
