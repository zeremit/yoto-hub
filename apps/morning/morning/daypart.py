"""Time-of-day classification for the all-day digest. Pure functions."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any, Optional


def parse_hhmm(value: str) -> dt.time:
    h, m = (int(x) for x in str(value).split(":"))
    return dt.time(h, m)


@dataclass(frozen=True)
class DaypartCfg:
    morning: dt.time = dt.time(5, 0)
    day: dt.time = dt.time(12, 0)
    evening: dt.time = dt.time(17, 0)
    night: dt.time = dt.time(20, 0)

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> "DaypartCfg":
        raw = config.get("dayparts") or (config.get("render") or {}).get("dayparts") or {}
        d = cls()
        return cls(
            morning=parse_hhmm(raw["morning"]) if "morning" in raw else d.morning,
            day=parse_hhmm(raw["day"]) if "day" in raw else d.day,
            evening=parse_hhmm(raw["evening"]) if "evening" in raw else d.evening,
            night=parse_hhmm(raw["night"]) if "night" in raw else d.night,
        )

    def boundaries(self) -> list[dt.time]:
        return [self.morning, self.day, self.evening, self.night]


def daypart_of(now: dt.datetime, cfg: Optional[DaypartCfg] = None) -> str:
    cfg = cfg or DaypartCfg()
    t = now.time()
    if cfg.morning <= t < cfg.day:
        return "morning"
    if cfg.day <= t < cfg.evening:
        return "day"
    if cfg.evening <= t < cfg.night:
        return "evening"
    return "night"


def target_date_of(now: dt.datetime, cfg: Optional[DaypartCfg] = None) -> dt.date:
    """Date the digest plans for: today in daytime, tomorrow at night (20:00..23:59)."""
    cfg = cfg or DaypartCfg()
    if daypart_of(now, cfg) == "night" and now.time() >= cfg.night:
        return now.date() + dt.timedelta(days=1)
    return now.date()


def next_boundary_after(now: dt.datetime, cfg: Optional[DaypartCfg] = None) -> dt.datetime:
    cfg = cfg or DaypartCfg()
    tz = now.tzinfo
    today = now.date()
    candidates = []
    for day_offset in (0, 1):
        d = today + dt.timedelta(days=day_offset)
        for b in cfg.boundaries():
            cand = dt.datetime.combine(d, b, tzinfo=tz)
            if cand > now:
                candidates.append(cand)
    return min(candidates)
