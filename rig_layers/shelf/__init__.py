"""Shelf installer package."""
from __future__ import annotations

from .install_shelf import (SHELF_NAME, command_string, install, remove_shelf, status,
                            uninstall)

__all__ = ['SHELF_NAME', 'command_string', 'install', 'remove_shelf', 'status', 'uninstall']
