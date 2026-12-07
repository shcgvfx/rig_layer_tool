"""Layer files and manifest on disk. Writes are atomic."""
from __future__ import annotations

import json
import os
import tempfile
from typing import Any, Dict, List, Optional

from .schema import (FORMAT_LAYER, FORMAT_MANIFEST, VERSION, Layer, Manifest,
                     SchemaError, layer_summary)

MANIFEST_NAME = 'manifest.json'


def atomic_write_json(path: str, data: Dict[str, Any]) -> str:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    handle = tempfile.NamedTemporaryFile('w', encoding='utf-8', delete=False,
                                         dir=directory, suffix='.tmp')
    try:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    finally:
        handle.close()
    os.replace(handle.name, path)
    return path


def read_json(path: str) -> Dict[str, Any]:
    with open(path, 'r', encoding='utf-8-sig') as stream:
        return json.load(stream)


def write_layer(directory: str, layer: Layer) -> str:
    if not layer.file:
        layer.file = '{}.json'.format(layer.id)
    path = os.path.join(directory, layer.file)
    return atomic_write_json(path, layer.to_dict())


def read_layer(path: str) -> Layer:
    data = read_json(path)
    if data.get('format') != FORMAT_LAYER:
        raise SchemaError('not a layer file: ' + path)
    layer = Layer.from_dict(data)
    layer.file = os.path.basename(path)
    return layer


def write_manifest(directory: str, manifest: Manifest) -> str:
    return atomic_write_json(os.path.join(directory, MANIFEST_NAME), manifest.to_dict())


def read_manifest(directory: str) -> Manifest:
    return Manifest.from_dict(read_json(os.path.join(directory, MANIFEST_NAME)))


def update_manifest(directory: str, layer: Layer, roots: Dict[str, str],
                    profile: str = '', rig: Optional[Dict[str, Any]] = None) -> Manifest:
    path = os.path.join(directory, MANIFEST_NAME)
    if os.path.exists(path):
        manifest = read_manifest(directory)
    else:
        manifest = Manifest()
    manifest.roots.update({key: value for key, value in roots.items() if value})
    if profile:
        manifest.profile = profile
    if rig:
        manifest.rig.update(rig)
    summary = layer_summary(layer)
    manifest.layers = [item for item in manifest.layers if item.get('id') != layer.id]
    manifest.layers.append(summary)
    manifest.layers.sort(key=lambda item: str(item.get('id')))
    write_manifest(directory, manifest)
    return manifest


def roots_beside(layer_path: str) -> Dict[str, str]:
    """Root mapping from the manifest next to a layer file.

    Layers written before the layer file carried its own roots only have the
    manifest, so an import falls back to it. A missing or unreadable manifest is
    not an error: the caller then reports that the roots have to be added by hand.
    """
    try:
        return read_manifest(os.path.dirname(os.path.abspath(layer_path))).roots
    except (OSError, ValueError, SchemaError):
        return {}


def list_layer_files(directory: str) -> List[str]:
    if not os.path.isdir(directory):
        return []
    return sorted(os.path.join(directory, name) for name in os.listdir(directory)
                  if name.endswith('.json') and name != MANIFEST_NAME)


def default_directory(scene_path: str = '') -> str:
    base = os.path.dirname(scene_path) if scene_path else os.getcwd()
    name = os.path.splitext(os.path.basename(scene_path))[0] if scene_path else 'untitled'
    return os.path.join(base, '{}_layers'.format(name))
