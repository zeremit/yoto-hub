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
import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional

from digest.blocks.countdown import next_occurrence
from digest.blocks.schedule import items_for_date, split_by_time, upcoming_notices
from digest.daypart import DaypartCfg, daypart_of, next_boundary_after, parse_hhmm, target_date_of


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
    config_digest: str = ""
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


def active_config_digest(config: dict[str, Any], now: dt.datetime) -> str:
    """Hash only config fields that affect the episode rendered at `now`."""
    dcfg = DaypartCfg.from_config(config)
    dp = daypart_of(now, dcfg)
    target = target_date_of(now, dcfg)

    raw_blocks = config.get("blocks") or [
        "greeting", "weather", "schedule", "countdown", "polish_word", "riddle", "goodbye", "music"
    ]
    active_blocks = []
    for entry in raw_blocks:
        if isinstance(entry, str):
            active_blocks.append(entry)
        elif isinstance(entry, dict):
            if entry.get("enabled") is False:
                continue
            allowed = entry.get("dayparts")
            if allowed and dp not in allowed:
                continue
            active_blocks.append(entry)

    active_names = {
        b if isinstance(b, str) else b.get("type")
        for b in active_blocks
    }

    if dp == "night":
        plan = items_for_date(config, target)
    else:
        _, plan = split_by_time(items_for_date(config, now.date()), now.time())
    notices = [
        {"date": d.isoformat(), "item": it}
        for d, it in upcoming_notices(config, now.date(), exclude_date=target)
    ]

    cd_cfg = config.get("countdown") or {}
    cd_window = int(cd_cfg.get("window_days", 30))
    active_cd = []
    for ev in cd_cfg.get("events") or []:
        if not isinstance(ev, dict) or not ev.get("date"):
            continue
        try:
            d = next_occurrence(ev["date"], now.date())
        except (ValueError, TypeError):
            continue
        if d is not None and (d - now.date()).days <= cd_window:
            active_cd.append(ev)

    wr_cfg = config.get("writer") or {}
    wr_prov = wr_cfg.get("provider", "local")
    llm_cfg = config.get("llm") or {}
    llm_prov = llm_cfg.get("provider", "gemini")
    tts_cfg = config.get("tts") or {}
    tts_prov = tts_cfg.get("provider", "piper")
    music_cfg = config.get("music") or {}

    relevant: dict[str, Any] = {
        "dp": dp,
        "target": target.isoformat(),
        "child": config.get("child"),
        "timezone": config.get("timezone"),
        "location": config.get("location"),
        "fallback": config.get("fallback"),
        "audio": config.get("audio"),
        "blocks": active_blocks,
        "schedule_plan": plan,
        "schedule_notices": notices,
        "kindergarten_hint": dp == "morning" and any(
            "садик" in str(i.get("title", "")).lower() or "przedszkole" in str(i.get("title", "")).lower()
            for i in items_for_date(config, target)
        ),
        "countdown": {"window_days": cd_window, "events": active_cd},
        "writer": {"provider": wr_prov, "opts": wr_cfg.get(wr_prov if wr_prov == "llm" else "options")},
        "llm": {"provider": llm_prov, "opts": llm_cfg.get(llm_prov)} if wr_prov == "llm" else None,
        "tts": {"provider": tts_prov, "opts": tts_cfg.get(tts_prov)},
        "music": music_cfg if (dp != "night" or music_cfg.get("play_at_night")) else None,
        "polish_word": config.get("polish_word") if "polish_word" in active_names else None,
        "riddle": config.get("riddle") if "riddle" in active_names else None,
    }
    raw = json.dumps(relevant, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def render_due(now: dt.datetime, last: Optional[RenderMeta], config_mtime: float,
               cfg: RenderCfg, episode_exists: bool = True,
               daypart: str = "", schedule_key: str = "",
               config_version: int = 0, config_digest: str = "") -> Optional[str]:
    """Return why a render is due, or None."""
    if last is None or not episode_exists:
        return "missing"
    last_at = last.rendered_dt.astimezone(now.tzinfo)
    if last_at.date() != now.date():
        return "new_day"
    if config_digest and last.config_digest:
        if config_digest != last.config_digest:
            return "config"
    elif config_mtime > last.config_mtime or config_version > last.config_version:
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
