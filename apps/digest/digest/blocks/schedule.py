"""Schedule block: remaining items today, or tomorrow's plan at night."""

from __future__ import annotations

import datetime as dt
import json
from typing import Any, Optional

from digest.blocks import block
from digest.core import Context, Segment
from digest.daypart import DaypartCfg, daypart_of, parse_hhmm, target_date_of
from yoto_common.ru_text import WEEKDAY_KEYS, WEEKDAYS, cardinal, date_words, plural, time_words


def _item_time(item: dict) -> str:
    """Return HH:MM for timed events, or empty string for all-day events."""
    if item.get("all_day"):
        return ""
    return str(item.get("time") or "").strip()


def items_for_date(config: dict[str, Any], date: dt.date) -> list[dict]:
    cfg = config.get("schedule", {}) or {}
    weekly = (cfg.get("weekly") or {}).get(WEEKDAY_KEYS[date.weekday()], []) or []
    items = list(weekly)
    special = (cfg.get("dates") or {}).get(date.isoformat())
    if isinstance(special, dict):
        if special.get("replace"):
            items = []
        items += special.get("items", []) or []
    elif isinstance(special, list):
        items += special
    return sorted(items, key=lambda i: _item_time(i) or "00:00")


def items_for_today(ctx: Context, opts: dict) -> list[dict]:
    return items_for_date(ctx.config, ctx.today)


def split_by_time(items: list[dict], current_time: dt.time) -> tuple[list[dict], list[dict]]:
    """Split items into (completed_or_started, remaining). Items without time stay remaining."""
    completed: list[dict] = []
    remaining: list[dict] = []
    for item in items:
        raw = _item_time(item)
        if raw and parse_hhmm(raw) <= current_time:
            completed.append(item)
        else:
            remaining.append(item)
    return completed, remaining


def active_schedule_key(config: dict[str, Any], now: dt.datetime) -> str:
    """Compact digest of the events visible at `now`; changes the instant an event starts."""
    dcfg = DaypartCfg.from_config(config)
    dp = daypart_of(now, dcfg)
    if dp == "night":
        target = target_date_of(now, dcfg)
        items = items_for_date(config, target)
    else:
        _, items = split_by_time(items_for_date(config, now.date()), now.time())
    summary = [(_item_time(i), str(i.get("title", ""))) for i in items]
    return json.dumps({"dp": dp, "items": summary}, ensure_ascii=False)


def next_event_at(config: dict[str, Any], now: dt.datetime) -> Optional[dt.datetime]:
    """Next start time in today's schedule (> now.time()), or None."""
    if daypart_of(now, DaypartCfg.from_config(config)) == "night":
        return None
    tz = now.tzinfo
    candidates = []
    for item in items_for_date(config, now.date()):
        raw = _item_time(item)
        if not raw:
            continue
        t = parse_hhmm(raw)
        if t > now.time():
            candidates.append(dt.datetime.combine(now.date(), t, tzinfo=tz))
    return min(candidates) if candidates else None


def has_kindergarten(ctx: Context) -> bool:
    """True if target date includes kindergarten (from schedule if configured, else Mon–Fri)."""
    cfg = ctx.config.get("schedule") or {}
    target = ctx.target_date
    if not cfg.get("weekly") and not cfg.get("dates"):
        return target.weekday() < 5
    for item in items_for_date(ctx.config, target):
        title = str(item.get("title", "")).lower()
        if ("садик" in title or "przedszkole" in title) and "нет" not in title:
            return True
    return False


def _format_item(item: dict, bring_prefix: str = "Не забудь взять") -> Segment:
    line = item["title"]
    if item.get("who"):
        line += f", {item['who']}"
    raw_time = _item_time(item)
    if raw_time:
        line = f"{time_words(raw_time).capitalize()} — {line}"
    else:
        line = line[0].upper() + line[1:]
    text = line + "."
    if item.get("bring"):
        text += f" {bring_prefix} {item['bring']}."
    if item.get("note"):
        text += f" {item['note']}"
    return Segment(text, pause=0.5)


def upcoming_notices(config: dict[str, Any], today: dt.date,
                     exclude_date: Optional[dt.date] = None) -> list[tuple[dt.date, dict]]:
    """Dated events with `notify_days > 0` whose window includes `today` (excluding `exclude_date`)."""
    dates_cfg = (config.get("schedule") or {}).get("dates") or {}
    out: list[tuple[dt.date, dict]] = []
    for raw_date, entry in sorted(dates_cfg.items()):
        try:
            ev_date = dt.date.fromisoformat(str(raw_date))
        except ValueError:
            continue
        if ev_date <= today or (exclude_date is not None and ev_date == exclude_date):
            continue
        days = (ev_date - today).days
        raw_items = entry.get("items", []) if isinstance(entry, dict) else (entry if isinstance(entry, list) else [])
        for item in raw_items or []:
            if not isinstance(item, dict):
                continue
            notify = int(item.get("notify_days") or 0)
            if notify > 0 and days <= notify:
                out.append((ev_date, item))
    return out


def _format_notice(today: dt.date, ev_date: dt.date, item: dict) -> Segment:
    if item.get("notify_text"):
        return Segment(str(item["notify_text"]), pause=0.6)
    days = (ev_date - today).days
    title = str(item.get("title", "")).strip()
    if days == 1:
        prefix = "Завтра"
    elif days == 2:
        prefix = "Послезавтра"
    else:
        prefix = f"Через {cardinal(days)} {plural(days, 'день', 'дня', 'дней')}"
    raw_time = _item_time(item)
    if raw_time:
        prefix = f"{prefix} {time_words(raw_time)}"
    return Segment(f"{prefix} — {title}.", pause=0.6)


@block("schedule")
def schedule(ctx: Context, opts: dict) -> list[Segment]:
    dp = ctx.daypart
    notices = upcoming_notices(ctx.config, ctx.today, exclude_date=ctx.target_date)
    notice_segs = [_format_notice(ctx.today, d, item) for d, item in notices]

    if dp == "night":
        target = ctx.target_date
        items = items_for_date(ctx.config, target)
        ctx.extra["schedule"] = {
            "mode": "tomorrow",
            "target_date": target.isoformat(),
            "items": items,
            "upcoming": [{"date": d.isoformat(), "title": it.get("title")} for d, it in notices],
        }
        prefix = "Завтра" if target > ctx.today else "Утром"
        if not items:
            if not opts.get("say_when_empty", True) and not notice_segs:
                return []
            segs = [Segment(f"{prefix} никаких занятий — выходной, целый день для игр!", pause=0.9)] if opts.get("say_when_empty", True) else []
        else:
            wd = WEEKDAYS[target.weekday()]
            segs = [Segment(f"{prefix} {wd}, {date_words(target)}. Вот что по плану.", pause=0.4)]
            segs += [_format_item(i, bring_prefix="Приготовь с вечера") for i in items]
        segs += notice_segs
        if segs:
            segs[-1].pause = 0.9
        return segs

    all_items = items_for_date(ctx.config, ctx.today)
    completed, items = split_by_time(all_items, ctx.now.time())
    ctx.extra["schedule"] = {
        "mode": "today",
        "target_date": ctx.today.isoformat(),
        "completed": completed,
        "remaining": items,
        "upcoming": [{"date": d.isoformat(), "title": it.get("title")} for d, it in notices],
    }
    if not items:
        if not opts.get("say_when_empty", True) and not notice_segs:
            return []
        if not opts.get("say_when_empty", True):
            segs = []
        elif completed:
            segs = [Segment(ctx.pick([
                "На сегодня все занятия уже закончились — можно отдыхать и играть!",
                "Все дела на сегодня уже позади, свободное время!",
            ]), pause=0.9)]
        else:
            segs = [Segment(ctx.pick([
                "Сегодня никаких занятий — целый день для игр!",
                "Сегодня у тебя свободный день!",
            ]), pause=0.9)]
        segs += notice_segs
        if segs:
            segs[-1].pause = 0.9
        return segs

    if completed:
        intro = ctx.pick([
            "Вот что ещё осталось сегодня.",
            "Посмотрим, что ещё впереди сегодня.",
        ])
    else:
        intro = ctx.pick([
            "Вот что у тебя сегодня.",
            "Давай посмотрим, что у нас сегодня по плану.",
            "Сегодняшний план такой.",
        ])
    segs = [Segment(intro, pause=0.4)] + [_format_item(i) for i in items] + notice_segs
    segs[-1].pause = 0.9
    return segs
