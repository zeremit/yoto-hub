"""Shared building blocks for yoto-hub apps."""

from __future__ import annotations

import importlib
import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Optional, TypeVar

if TYPE_CHECKING:
    import httpx

__version__ = "0.1.0"

log = logging.getLogger(__name__)
T = TypeVar("T")
RETRYABLE_STATUS_CODES = frozenset({408, 429, 500, 502, 503, 504})


def import_object(spec: str) -> Any:
    """Import 'package.module:attr' (or just 'package.module')."""
    module_name, _, attr = spec.partition(":")
    module = importlib.import_module(module_name)
    return getattr(module, attr) if attr else module


def _retry_delay(attempt: int, err: Exception, backoff: tuple[float, ...], status_err_cls: type[Exception]) -> float:
    if isinstance(err, status_err_cls):
        raw = err.response.headers.get("Retry-After", "").strip()  # type: ignore[attr-defined]
        if raw.isdigit():
            return min(float(raw), 30.0)
    return backoff[min(attempt, len(backoff) - 1)]


def request_with_retry(
    fn: Callable[[], httpx.Response],
    *,
    retries: int = 3,
    backoff: tuple[float, ...] = (1.0, 3.0, 7.0),
    sleep: Optional[Callable[[float], None]] = None,
    label: str = "HTTP request",
) -> httpx.Response:
    """Run an HTTP call, retrying transient network errors, 408/429, and 5xx."""
    import httpx  # lazy so stdlib-only tools importing yoto_common.yoto don't require httpx

    attempts = max(1, retries + 1)
    wait = sleep or time.sleep
    for attempt in range(attempts):
        try:
            r = fn()
            r.raise_for_status()
            return r
        except (httpx.TransportError, httpx.HTTPStatusError) as err:
            retryable = isinstance(err, httpx.TransportError) or (
                err.response.status_code in RETRYABLE_STATUS_CODES
            )
            if not retryable or attempt >= attempts - 1:
                raise
            delay = _retry_delay(attempt, err, backoff, httpx.HTTPStatusError)
            log.warning("%s failed (%s); retrying in %.1fs (%d/%d)",
                        label, err, delay, attempt + 1, retries)
            if delay > 0:
                wait(delay)
    raise AssertionError("unreachable")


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
