"""Build the morning episode (list of Segments) from configured blocks."""

from __future__ import annotations

import datetime as dt
import logging
import random
from typing import Any, Optional
from zoneinfo import ZoneInfo

import httpx

from morning.blocks import get_block
from morning.core import Context, Segment

log = logging.getLogger(__name__)

DEFAULT_BLOCKS = ["greeting", "weather", "schedule", "countdown", "polish_word", "riddle", "goodbye", "music"]


def tz_of(config: dict[str, Any]) -> ZoneInfo:
    return ZoneInfo(config.get("timezone", "Europe/Warsaw"))


def build_segments(config: dict[str, Any], now: Optional[dt.datetime] = None,
                   http: Optional[httpx.Client] = None) -> list[Segment]:
    """Run every configured block in order. A failing block is logged and skipped."""
    now = now or dt.datetime.now(tz_of(config))
    own_http = http is None
    ctx = Context(
        today=now.date(),
        now=now,
        config=config,
        rng=random.Random(now.date().toordinal()),
        http=http or httpx.Client(headers={"User-Agent": "yoto-hub-morning/1.0"}),
    )
    segments: list[Segment] = []
    try:
        for entry in config.get("blocks") or DEFAULT_BLOCKS:
            if isinstance(entry, str):
                name, opts = entry, {}
            else:
                opts = dict(entry)
                name = opts.pop("type")
                if opts.pop("enabled", True) is False:
                    continue
            try:
                segments += get_block(name)(ctx, opts)
            except Exception:
                log.exception("Block '%s' failed, skipping", name)
    finally:
        if own_http:
            ctx.http.close()
    return segments


def fallback_segments(config: dict[str, Any]) -> list[Segment]:
    """Short placeholder served while today's episode is not ready yet."""
    name = (config.get("child") or {}).get("name", "малыш")
    text = (config.get("fallback") or {}).get(
        "text", f"Доброе утро, {name}! Выпуск ещё готовится. Приложи карточку через минутку!"
    )
    return [Segment(text, pause=0.5)]
