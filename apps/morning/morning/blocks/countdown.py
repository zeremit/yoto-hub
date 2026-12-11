"""Countdowns to holidays and birthdays.

countdown:
  window_days: 30
  events:
    - name: Новый год          # nominative: "Завтра Новый год!"
      name_gen: Нового года    # genitive:   "До Нового года осталось ..."
      date: "01-01"            # MM-DD (yearly) or YYYY-MM-DD (once)
"""

from __future__ import annotations

import datetime as dt

from morning.blocks import block
from morning.core import Context, Segment
from yoto_common.ru_text import cardinal, plural


def next_occurrence(spec: str, today: dt.date) -> dt.date | None:
    parts = [int(p) for p in str(spec).split("-")]
    if len(parts) == 3:
        d = dt.date(*parts)
        return d if d >= today else None
    month, day = parts
    d = dt.date(today.year, month, day)
    return d if d >= today else dt.date(today.year + 1, month, day)


@block("countdown")
def countdown(ctx: Context, opts: dict) -> list[Segment]:
    cfg = ctx.config.get("countdown", {}) or {}
    window = int(opts.get("window_days", cfg.get("window_days", 30)))
    upcoming = []
    for ev in cfg.get("events", []) or []:
        d = next_occurrence(ev["date"], ctx.today)
        if d is None:
            continue
        days = (d - ctx.today).days
        if days <= window:
            upcoming.append((days, ev))
    upcoming.sort(key=lambda x: x[0])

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
