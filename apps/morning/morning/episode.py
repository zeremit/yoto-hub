"""Build the daypart digest (list of Segments) from configured blocks."""

from __future__ import annotations

import datetime as dt
import logging
import random
from collections import Counter
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

import httpx

from morning.blocks import get_block
from morning.core import Context, Segment
from morning.daypart import DaypartCfg, daypart_of
from morning.writer import create_writer

log = logging.getLogger(__name__)

DEFAULT_BLOCKS = ["greeting", "weather", "schedule", "countdown", "polish_word", "riddle", "goodbye", "music"]
_DAYPART_SEED = {"morning": 1, "day": 2, "evening": 3, "night": 4}


def tz_of(config: dict[str, Any]) -> ZoneInfo:
    return ZoneInfo(config.get("timezone", "Europe/Warsaw"))


def build_episode(config: dict[str, Any], now: Optional[dt.datetime] = None,
                  http: Optional[httpx.Client] = None,
                  work_dir: Optional[Path] = None,
                  no_cache: bool = False) -> tuple[list[Segment], dict[str, Any]]:
    """Run blocks + writer; return (segments, extra_state)."""
    now = now or dt.datetime.now(tz_of(config))
    dp = daypart_of(now, DaypartCfg.from_config(config))
    seed = now.date().toordinal() * 10 + _DAYPART_SEED.get(dp, 0)
    own_http = http is None
    ctx = Context(
        today=now.date(),
        now=now,
        config=config,
        rng=random.Random(seed),
        http=http or httpx.Client(headers={"User-Agent": "yoto-hub-morning/1.0"}),
        refresh_cache=no_cache,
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
                allowed_dp = opts.pop("dayparts", None)
                if allowed_dp and dp not in allowed_dp:
                    continue
            try:
                produced = get_block(name)(ctx, opts)
                for s in produced:
                    if not s.block:
                        s.block = name
                segments += produced
            except Exception:
                log.exception("Block '%s' failed, skipping", name)

        spoken = [s for s in segments if not s.audio_file]
        audio = [s for s in segments if s.audio_file]
        counts = ", ".join(f"{k}={v}" for k, v in Counter(s.block or "?" for s in spoken).items())
        log.info("Blocks built (%s): %d spoken (%s), %d music", dp, len(spoken), counts or "none", len(audio))
        try:
            spoken = create_writer(config).write(spoken, ctx, work_dir=work_dir)
        except Exception as e:
            log.exception("Text writer failed, falling back to local templates")
            ctx.extra["writer"] = {
                "provider": (config.get("writer") or {}).get("provider", "local"),
                "fallback": True,
                "error": {
                    "at": dt.datetime.now(now.tzinfo).isoformat(timespec="seconds"),
                    "message": f"{type(e).__name__}: {e}",
                },
            }
        return spoken + audio, ctx.extra
    finally:
        if own_http:
            ctx.http.close()


def build_segments(config: dict[str, Any], now: Optional[dt.datetime] = None,
                   http: Optional[httpx.Client] = None,
                   work_dir: Optional[Path] = None) -> list[Segment]:
    segments, _ = build_episode(config, now=now, http=http, work_dir=work_dir)
    return segments


def fallback_segments(config: dict[str, Any]) -> list[Segment]:
    """Short placeholder served while today's episode is not ready yet."""
    name = (config.get("child") or {}).get("name", "малыш")
    text = (config.get("fallback") or {}).get(
        "text", f"Привет, {name}! Выпуск ещё готовится. Приложи карточку через минутку!"
    )
    return [Segment(text, pause=0.5)]
