"""When to render, and which file to serve. Pure functions: no clocks, no I/O.

Rendering is never done on request. Instead the episode is pre-rendered whenever:
  * the file is missing,
  * the calendar day changed,
  * config.yaml changed,
  * the daypart changed (05:00 / 12:00 / 17:00 / 20:00),
  * an event in today's schedule just started/passed,
  * the daily warm render at `daily_at` is due, or
  * the weather refresh interval elapsed (morning window or daytime interval).
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional

from morning.daypart import DaypartCfg, next_boundary_after, parse_hhmm


@dataclass(frozen=True)
class RenderCfg:
    daily_at: dt.time = dt.time(5, 30)
    window_start: dt.time = dt.time(6, 0)
    window_end: dt.time = dt.time(10, 0)
    every_minutes: int = 20
    outside_window_minutes: int = 60  # daytime weather check (10:00..daytime_end); 0 disables
    daytime_end: dt.time = dt.time(22, 0)
    stale_behavior: str = "fallback"  # fallback | yesterday
    cache_days: int = 14  # delete tts-cache / text-cache files unused for N days (0 disables)

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> "RenderCfg":
        r = config.get("render") or {}
        w = r.get("window") or {}
        d = cls()
        return cls(
            daily_at=parse_hhmm(r["daily_at"]) if "daily_at" in r else d.daily_at,
            window_start=parse_hhmm(w["start"]) if "start" in w else d.window_start,
            window_end=parse_hhmm(w["end"]) if "end" in w else d.window_end,
            every_minutes=int(w.get("every_minutes", d.every_minutes)),
            outside_window_minutes=int(r.get("outside_window_minutes", d.outside_window_minutes)),
            daytime_end=parse_hhmm(r["daytime_end"]) if "daytime_end" in r else d.daytime_end,
            stale_behavior=str(r.get("stale_behavior", d.stale_behavior)),
            cache_days=int(r.get("cache_days", d.cache_days)),
        )


@dataclass
class RenderMeta:
    """Persisted next to the episode so a container restart doesn't force a re-render."""

    rendered_at: str  # ISO datetime with offset
    render_seconds: float
    config_mtime: float
    config_version: int = 0
    reason: str = ""
    duration_seconds: Optional[float] = None
    daypart: str = ""
    schedule_key: str = ""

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
            raw = json.loads(path.read_text())
            known = {f for f in cls.__dataclass_fields__}
            return cls(**{k: v for k, v in raw.items() if k in known})
        except (FileNotFoundError, ValueError, TypeError):
            return None


def _in_window(t: dt.time, cfg: RenderCfg) -> bool:
    return cfg.window_start <= t < cfg.window_end


def render_due(now: dt.datetime, last: Optional[RenderMeta], config_mtime: float,
               cfg: RenderCfg, episode_exists: bool = True,
               daypart: str = "", schedule_key: str = "",
               config_version: int = 0) -> Optional[str]:
    """Return why a render is due, or None."""
    if last is None or not episode_exists:
        return "missing"
    last_at = last.rendered_dt.astimezone(now.tzinfo)
    if last_at.date() != now.date():
        return "new_day"
    if config_mtime > last.config_mtime or config_version > last.config_version:
        return "config"
    if daypart and last.daypart != daypart:
        return "daypart"
    if schedule_key and last.schedule_key != schedule_key:
        return "schedule"
    daily = dt.datetime.combine(now.date(), cfg.daily_at, tzinfo=now.tzinfo)
    if now >= daily > last_at:
        return "daily"
    elapsed_min = (now - last_at).total_seconds() / 60
    if _in_window(now.time(), cfg):
        if elapsed_min >= cfg.every_minutes:
            return "window"
    elif (cfg.outside_window_minutes
          and cfg.window_end <= now.time() < cfg.daytime_end
          and elapsed_min >= cfg.outside_window_minutes):
        return "interval"
    return None


def next_render_at(now: dt.datetime, last: Optional[RenderMeta], cfg: RenderCfg,
                   dcfg: Optional[DaypartCfg] = None,
                   next_event: Optional[dt.datetime] = None) -> dt.datetime:
    """Best estimate of the next scheduled render (for /health)."""
    if last is None:
        return now
    last_at = last.rendered_dt.astimezone(now.tzinfo)
    tz = now.tzinfo
    today = now.date()
    candidates = [
        dt.datetime.combine(today + dt.timedelta(days=1), dt.time(0, 0), tzinfo=tz),
        next_boundary_after(now, dcfg),
    ]
    if next_event is not None and next_event > now:
        candidates.append(next_event)
    daily = dt.datetime.combine(today, cfg.daily_at, tzinfo=tz)
    if last_at < daily:
        candidates.append(max(daily, now))
    start = dt.datetime.combine(today, cfg.window_start, tzinfo=tz)
    end = dt.datetime.combine(today, cfg.window_end, tzinfo=tz)
    day_end = dt.datetime.combine(today, cfg.daytime_end, tzinfo=tz)
    if now < start:
        candidates.append(start)
    elif now < end:
        nxt = max(last_at + dt.timedelta(minutes=cfg.every_minutes), now)
        if nxt < end:
            candidates.append(nxt)
        elif cfg.outside_window_minutes:
            after_win = max(last_at + dt.timedelta(minutes=cfg.outside_window_minutes), end)
            if after_win < day_end:
                candidates.append(after_win)
    elif cfg.outside_window_minutes and now < day_end:
        nxt = max(last_at + dt.timedelta(minutes=cfg.outside_window_minutes), now)
        if nxt < day_end:
            candidates.append(nxt)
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
