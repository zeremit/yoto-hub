"""Today's activities: weekly schedule + one-off dates from config.yaml.

schedule:
  weekly:
    tuesday:
      - time: "16:00"
        title: логопед
        who: Анна Сергеевна
        bring: тетрадку с заданиями
        note: "Давай разомнём язычок: ла-ла-ла, ло-ло-ло!"
  dates:
    "2026-12-24":            # list -> added to the weekly items
      - title: в гости к бабушке
    "2026-12-31":            # dict with replace -> weekly items ignored
      replace: true
      items: []

Later a calendar (iCal) source can feed the same structure.
"""

from __future__ import annotations

from morning.blocks import block
from morning.core import Context, Segment
from yoto_common.ru_text import WEEKDAY_KEYS, time_words


def items_for_today(ctx: Context, opts: dict) -> list[dict]:
    cfg = ctx.config.get("schedule", {}) or {}
    weekly = (cfg.get("weekly") or {}).get(WEEKDAY_KEYS[ctx.today.weekday()], []) or []
    items = list(weekly)
    special = (cfg.get("dates") or {}).get(ctx.today.isoformat())
    if isinstance(special, dict):
        if special.get("replace"):
            items = []
        items += special.get("items", []) or []
    elif isinstance(special, list):
        items += special
    return sorted(items, key=lambda i: str(i.get("time", "00:00")))


def has_kindergarten(ctx: Context) -> bool:
    """True if today includes kindergarten (from schedule if configured, else Mon–Fri)."""
    cfg = ctx.config.get("schedule") or {}
    if not cfg.get("weekly") and not cfg.get("dates"):
        return ctx.today.weekday() < 5
    for item in items_for_today(ctx, {}):
        title = str(item.get("title", "")).lower()
        if ("садик" in title or "przedszkole" in title) and "нет" not in title:
            return True
    return False


@block("schedule")
def schedule(ctx: Context, opts: dict) -> list[Segment]:
    items = items_for_today(ctx, opts)
    if not items:
        if not opts.get("say_when_empty", True):
            return []
        return [Segment(ctx.pick([
            "Сегодня никаких занятий — целый день для игр!",
            "Сегодня у тебя свободный день!",
        ]), pause=0.9)]

    intro = ctx.pick([
        "Вот что у тебя сегодня.",
        "Давай посмотрим, что у нас сегодня по плану.",
        "Сегодняшний план такой.",
    ])
    segs = [Segment(intro, pause=0.4)]
    for item in items:
        line = item["title"]
        if item.get("who"):
            line += f", {item['who']}"
        if item.get("time"):
            line = f"{time_words(str(item['time'])).capitalize()} — {line}"
        else:
            line = line[0].upper() + line[1:]
        text = line + "."
        if item.get("bring"):
            text += f" Не забудь взять {item['bring']}."
        if item.get("note"):
            text += f" {item['note']}"
        segs.append(Segment(text, pause=0.5))
    segs[-1].pause = 0.9
    return segs
