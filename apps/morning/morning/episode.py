"""Build the morning episode (list of Segments) from configured blocks."""

from __future__ import annotations

import datetime as dt
import logging
import random
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

import httpx

from morning.blocks import get_block
from morning.core import Context, Segment
from morning.writer import create_writer

log = logging.getLogger(__name__)

DEFAULT_BLOCKS = ["greeting", "weather", "schedule", "countdown", "polish_word", "riddle", "goodbye", "music"]


def tz_of(config: dict[str, Any]) -> ZoneInfo:
    return ZoneInfo(config.get("timezone", "Europe/Warsaw"))


def build_segments(config: dict[str, Any], now: Optional[dt.datetime] = None,
                   http: Optional[httpx.Client] = None,
                   work_dir: Optional[Path] = None) -> list[Segment]:
    """Run every configured block, then pass spoken segments through the text writer."""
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
        spoken = [s for s in segments if not s.audio_file]
        audio = [s for s in segments if s.audio_file]
        try:
            spoken = create_writer(config).write(spoken, ctx, work_dir=work_dir)
        except Exception:
            log.exception("Text writer failed, falling back to local templates")
        return spoken + audio
    finally:
        if own_http:
            ctx.http.close()


def fallback_segments(config: dict[str, Any]) -> list[Segment]:
    """Short placeholder served while today's episode is not ready yet."""
    name = (config.get("child") or {}).get("name", "малыш")
    text = (config.get("fallback") or {}).get(
        "text", f"Доброе утро, {name}! Выпуск ещё готовится. Приложи карточку через минутку!"
    )
    return [Segment(text, pause=0.5)]
