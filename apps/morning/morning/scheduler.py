"""When to render, and which file to serve. Pure functions: no clocks, no I/O.

Rendering is never done on request (the player fetches the stream at play time
and would time out). Instead the episode is pre-rendered:

  * a full render daily at `daily_at` (fills the TTS cache),
  * re-renders every `every_minutes` inside the morning `window` (fresh weather),
  * a render on a new day, on config change, or if the episode is missing.
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional


def _hhmm(value: str) -> dt.time:
    h, m = (int(x) for x in str(value).split(":"))
    return dt.time(h, m)


@dataclass(frozen=True)
class RenderCfg:
    daily_at: dt.time = dt.time(5, 30)
    window_start: dt.time = dt.time(6, 0)
    window_end: dt.time = dt.time(10, 0)
    every_minutes: int = 20
    outside_window_minutes: int = 0  # 0 = never outside the window
    stale_behavior: str = "fallback"  # fallback | yesterday

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> "RenderCfg":
        r = config.get("render") or {}
        w = r.get("window") or {}
        d = cls()
        return cls(
            daily_at=_hhmm(r["daily_at"]) if "daily_at" in r else d.daily_at,
            window_start=_hhmm(w["start"]) if "start" in w else d.window_start,
            window_end=_hhmm(w["end"]) if "end" in w else d.window_end,
            every_minutes=int(w.get("every_minutes", d.every_minutes)),
            outside_window_minutes=int(r.get("outside_window_minutes", d.outside_window_minutes)),
            stale_behavior=str(r.get("stale_behavior", d.stale_behavior)),
        )


@dataclass
class RenderMeta:
    """Persisted next to the episode so a container restart doesn't force a re-render."""

    rendered_at: str  # ISO datetime with offset
    render_seconds: float
    config_mtime: float
    reason: str = ""
    duration_seconds: Optional[float] = None

    @property
    def rendered_dt(self) -> dt.datetime:
        return dt.datetime.fromisoformat(self.rendered_at)

    @property
    def date(self) -> dt.date:
        return self.rendered_dt.date()

    def save(self, path: Path) -> None:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2))
        tmp.replace(path)

    @classmethod
    def load(cls, path: Path) -> Optional["RenderMeta"]:
        try:
            return cls(**json.loads(path.read_text()))
        except (FileNotFoundError, ValueError, TypeError):
            return None


def _in_window(t: dt.time, cfg: RenderCfg) -> bool:
    return cfg.window_start <= t < cfg.window_end


def render_due(now: dt.datetime, last: Optional[RenderMeta], config_mtime: float,
               cfg: RenderCfg, episode_exists: bool = True) -> Optional[str]:
    """Return why a render is due ('missing', 'new_day', 'config', 'daily', 'window',
    'interval'), or None."""
    if last is None or not episode_exists:
        return "missing"
    last_at = last.rendered_dt.astimezone(now.tzinfo)
    if last_at.date() != now.date():
        return "new_day"
    if config_mtime > last.config_mtime:
        return "config"
    daily = dt.datetime.combine(now.date(), cfg.daily_at, tzinfo=now.tzinfo)
    if now >= daily > last_at:
        return "daily"
    elapsed_min = (now - last_at).total_seconds() / 60
    if _in_window(now.time(), cfg):
        if elapsed_min >= cfg.every_minutes:
            return "window"
    elif cfg.outside_window_minutes and elapsed_min >= cfg.outside_window_minutes:
        return "interval"
    return None


def next_render_at(now: dt.datetime, last: Optional[RenderMeta], cfg: RenderCfg) -> dt.datetime:
    """Best estimate of the next scheduled render (for /health)."""
    if last is None:
        return now
    last_at = last.rendered_dt.astimezone(now.tzinfo)
    tz = now.tzinfo
    today = now.date()
    candidates = [dt.datetime.combine(today + dt.timedelta(days=1), dt.time(0, 0), tzinfo=tz)]
    daily = dt.datetime.combine(today, cfg.daily_at, tzinfo=tz)
    if last_at < daily:
        candidates.append(max(daily, now))
    start = dt.datetime.combine(today, cfg.window_start, tzinfo=tz)
    end = dt.datetime.combine(today, cfg.window_end, tzinfo=tz)
    if now < start:
        candidates.append(start)
    elif now < end:
        nxt = max(last_at + dt.timedelta(minutes=cfg.every_minutes), now)
        if nxt < end:
            candidates.append(nxt)
    if cfg.outside_window_minutes and not (start <= now < end):
        candidates.append(max(last_at + dt.timedelta(minutes=cfg.outside_window_minutes), now))
    return min(candidates)


def choose_file(today: dt.date, last: Optional[RenderMeta], cfg: RenderCfg,
                episode_exists: bool, fallback_exists: bool) -> Optional[str]:
    """Which file to serve right now: 'episode', 'fallback' or None (nothing ready)."""
    fresh = episode_exists and last is not None and last.date == today
    if fresh:
        return "episode"
    if cfg.stale_behavior == "yesterday" and episode_exists:
        return "episode"
    if fallback_exists:
        return "fallback"
    return "episode" if episode_exists else None
