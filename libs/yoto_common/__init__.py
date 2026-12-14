"""Shared building blocks for yoto-hub apps."""

from __future__ import annotations

import importlib
import time
from pathlib import Path
from typing import Any, Optional

__version__ = "0.1.0"


def import_object(spec: str) -> Any:
    """Import 'package.module:attr' (or just 'package.module')."""
    module_name, _, attr = spec.partition(":")
    module = importlib.import_module(module_name)
    return getattr(module, attr) if attr else module


def prune_old_files(
    directory: Path,
    max_age_days: int,
    *,
    suffixes: tuple[str, ...] = (),
    now_ts: Optional[float] = None,
) -> int:
    """Delete files under `directory` whose mtime is older than `max_age_days`.

    Returns the number of deleted files. `max_age_days <= 0` disables pruning.
    """
    if max_age_days <= 0 or not directory.exists():
        return 0
    cutoff = (time.time() if now_ts is None else now_ts) - max_age_days * 86400
    removed = 0
    for p in directory.rglob("*"):
        if not p.is_file():
            continue
        if suffixes and p.suffix not in suffixes:
            continue
        try:
            if p.stat().st_mtime < cutoff:
                p.unlink(missing_ok=True)
                removed += 1
        except OSError:
            pass
    return removed
