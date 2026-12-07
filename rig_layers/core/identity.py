"""Resolve stored references back to scene nodes.

Resolution never guesses: an ambiguous match is reported, not picked.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional

from .schema import AMBIGUOUS, BLOCKED, MISSING, OK, Ref


def short_name(path: str) -> str:
    """Namespace stripped leaf name."""
    return path.rsplit('|', 1)[-1].rsplit(':', 1)[-1]


def strip_numeric_suffix(name: str) -> str:
    return re.sub(r'\d+$', '', name)


@dataclass
class Resolution:
    path: str = ''
    status: str = MISSING
    reason: str = ''

    @property
    def ok(self) -> bool:
        return self.status == OK


class Resolver:
    """Resolves a :class:`Ref` against the current scene.

    Order: exact root relative path, unique leaf name under the root,
    alias variants, then ambiguity or missing.
    """

    def __init__(self, scene, roots: Optional[Dict[str, str]] = None,
                 aliases: Optional[Dict[str, List[str]]] = None,
                 strip_digits: bool = False):
        self.scene = scene
        self.roots: Dict[str, str] = dict(roots or {})
        self.strip_digits = bool(strip_digits)
        self.aliases: Dict[str, List[str]] = {}
        for canonical, variants in (aliases or {}).items():
            names = [canonical] + [str(item) for item in (variants or [])]
            for name in names:
                self.aliases.setdefault(self._key(name), []).extend(
                    other for other in names if other != name)

    @staticmethod
    def _key(name: str) -> str:
        return short_name(name).lower()

    def _compare(self, name: str) -> str:
        return self._key(strip_numeric_suffix(name) if self.strip_digits else name)

    def root_path(self, key: str) -> str:
        path = self.roots.get(key)
        if not path:
            raise KeyError('unknown root key: {} (add it to the roots table, or import '
                           'the layer from the folder it was exported to)'.format(key))
        return path

    def alias_names(self, name: str) -> List[str]:
        return list(dict.fromkeys(self.aliases.get(self._key(name), [])))

    def candidates(self, root_key: str, name: str) -> List[str]:
        root = self.root_path(root_key)
        nodes = [root] + list(self.scene.descendants(root))
        wanted = self._compare(name)
        return [node for node in nodes if self._compare(node) == wanted]

    def make_ref(self, root_key: str, path: str) -> Ref:
        root = self.root_path(root_key)
        rel = path[len(root) + 1:] if path.startswith(root + '|') else short_name(path)
        return Ref(root=root_key, name=short_name(path), type=self.scene.node_type(path), rel=rel)

    def resolve(self, ref: Ref) -> Resolution:
        try:
            root = self.root_path(ref.root)
        except KeyError as error:
            return Resolution(status=BLOCKED,
                              reason=str(error.args[0]) if error.args else str(error))
        if not self.scene.exists(root):
            return Resolution(status=MISSING, reason='root {} not in scene: {}'.format(
                ref.root, root))
        if ref.rel:
            exact = root + '|' + ref.rel
            if self.scene.exists(exact):
                actual = self.scene.node_type(exact)
                if actual != ref.type:
                    return Resolution(path=exact, status=BLOCKED,
                                      reason='type mismatch: expected {}, found {}'.format(
                                          ref.type, actual))
                return Resolution(path=exact, status=OK)
        names = [ref.name] + self.alias_names(ref.name)
        found: List[str] = []
        for name in names:
            for node in self.candidates(ref.root, name):
                if node not in found:
                    found.append(node)
        typed = [node for node in found if self.scene.node_type(node) == ref.type]
        if len(typed) == 1:
            return Resolution(path=typed[0], status=OK)
        if len(typed) > 1:
            return Resolution(status=AMBIGUOUS, reason='{} candidates for {}: {}'.format(
                len(typed), ref.name, ', '.join(short_name(node) for node in typed)))
        if found:
            return Resolution(path=found[0], status=BLOCKED,
                              reason='type mismatch: expected {}, found {}'.format(
                                  ref.type, self.scene.node_type(found[0])))
        return Resolution(status=MISSING, reason='{} not found under {}'.format(
            ref.name, root))
