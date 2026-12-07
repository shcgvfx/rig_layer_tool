"""Read-only converters for existing JSON formats. They never write source files."""
from __future__ import annotations

from .common import convert_constraint_records

__all__ = ['convert_constraint_records']
