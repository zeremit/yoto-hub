"""Countdowns to holidays and birthdays.

countdown:
  window_days: 30
  events:
    - name: Новый год          # nominative: "Завтра Новый год!"
      name_gen: Нового года    # genitive:   "До Нового года осталось ..."
      date: "01-01"            # MM-DD, YYYY-MM-DD, <tradition>:<slug>, or easter[±N]
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Optional

from digest.blocks import block
from digest.core import Context, Segment
from yoto_common.holidays import get_holiday, next_date_spec
from yoto_common.ru_text import cardinal, plural


def next_occurrence(
    spec: str, today: dt.date, config: dict[str, Any] | None = None
) -> dt.date | None:
    d = next_date_spec(spec, today, config)
    if d is None or d < today:
        return None
    return d


def active_events(config: dict[str, Any], today: dt.date,
                  default_window: Optional[int] = None) -> list[tuple[int, dict]]:
    """Return `(days_left, event)` pairs within each event's window, sorted soonest-first."""
    cfg = config.get("countdown", {}) or {}
    base_window = int(default_window if default_window is not None else cfg.get("window_days", 30))
    upcoming: list[tuple[int, dict]] = []
    for ev in cfg.get("events", []) or []:
        if not isinstance(ev, dict) or not ev.get("date"):
            continue
        try:
            d = next_occurrence(ev["date"], today, config)
        except (ValueError, TypeError):
            continue
        if d is None:
            continue
        ev_win_raw = ev.get("window_days")
        ev_window = int(ev_win_raw) if ev_win_raw not in (None, "") else base_window
        days = (d - today).days
        if days <= ev_window:
            h = get_holiday(str(ev["date"]), config)
            merged = dict(ev)
            if h is not None:
                merged.setdefault("name", h.name)
                if not merged.get("name"):
                    merged["name"] = h.name
                if not merged.get("name_gen"):
                    merged["name_gen"] = h.name_gen
            upcoming.append((days, merged))
    upcoming.sort(key=lambda x: x[0])
    return upcoming


@block("countdown")
def countdown(ctx: Context, opts: dict) -> list[Segment]:
    upcoming = active_events(ctx.config, ctx.today, default_window=opts.get("window_days"))

    lines = []
    for days, ev in upcoming[: int(opts.get("max_items", 2))]:
        name, gen = ev["name"], ev.get("name_gen", ev["name"])
        if days == 0:
            lines.append(ev.get("today_text", f"Сегодня {name}! Ура!"))
        elif days == 1:
            lines.append(f"Завтра {name}!")
        else:
            verb = plural(days, "остался", "осталось", "осталось")
            noun = plural(days, "день", "дня", "дней")
            lines.append(f"До {gen} {verb} {cardinal(days)} {noun}.")
    if not lines:
        return []
    return [Segment(" ".join(lines), pause=0.9)]
