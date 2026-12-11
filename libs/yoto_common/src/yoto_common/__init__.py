"""Shared building blocks for yoto-hub apps."""

from __future__ import annotations

import importlib
from typing import Any

__version__ = "0.1.0"


def import_object(spec: str) -> Any:
    """Import 'package.module:attr' (or just 'package.module')."""
    module_name, _, attr = spec.partition(":")
    module = importlib.import_module(module_name)
    return getattr(module, attr) if attr else module
