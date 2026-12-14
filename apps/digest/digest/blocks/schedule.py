"""Schedule block: remaining items today, or tomorrow's plan at night."""

from __future__ import annotations

import datetime as dt
import json
from typing import Any, Optional

from digest.blocks import block
from digest.core import Context, Segment
from digest.daypart import DaypartCfg, daypart_of, parse_hhmm, target_date_of
from yoto_common.ru_text import WEEKDAY_KEYS, WEEKDAYS, date_words, time_words


def items_for_date(config: dict[str, Any], date: dt.date) -> list[dict]:
    cfg = config.get("schedule", {}) or {}
    weekly_map = cfg.get("weekly") or {}
    key = WEEKDAY_KEYS[date.weekday()]
    weekly = weekly_map.get(key)
    if weekly is None:
        weekly = weekly_map.get(key[:3])
    items = list(weekly or [])
    special = (cfg.get("dates") or {}).get(date.isoformat())
    if isinstance(special, dict):
        if special.get("replace"):
            items = []
        items += special.get("items", []) or []
    elif isinstance(special, list):
        items += special
    return sorted(items, key=lambda i: str(i.get("time", "00:00")))


def items_for_today(ctx: Context, opts: dict) -> list[dict]:
    return items_for_date(ctx.config, ctx.today)


def split_by_time(items: list[dict], current_time: dt.time) -> tuple[list[dict], list[dict]]:
    """Split items into (completed_or_started, remaining). Items without time stay remaining."""
    completed: list[dict] = []
    remaining: list[dict] = []
    for item in items:
        raw = item.get("time")
        if raw and parse_hhmm(str(raw)) <= current_time:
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
    summary = [(str(i.get("time", "")), str(i.get("title", ""))) for i in items]
    return json.dumps({"dp": dp, "items": summary}, ensure_ascii=False)


def next_event_at(config: dict[str, Any], now: dt.datetime) -> Optional[dt.datetime]:
    """Next start time in today's schedule (> now.time()), or None."""
    if daypart_of(now, DaypartCfg.from_config(config)) == "night":
        return None
    tz = now.tzinfo
    candidates = []
    for item in items_for_date(config, now.date()):
        raw = item.get("time")
        if not raw:
            continue
        t = parse_hhmm(str(raw))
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
    if item.get("time"):
        line = f"{time_words(str(item['time'])).capitalize()} — {line}"
    else:
        line = line[0].upper() + line[1:]
    text = line + "."
    if item.get("bring"):
        text += f" {bring_prefix} {item['bring']}."
    if item.get("note"):
        text += f" {item['note']}"
    return Segment(text, pause=0.5)


@block("schedule")
def schedule(ctx: Context, opts: dict) -> list[Segment]:
    dp = ctx.daypart
    if dp == "night":
        target = ctx.target_date
        items = items_for_date(ctx.config, target)
        ctx.extra["schedule"] = {"mode": "tomorrow", "target_date": target.isoformat(), "items": items}
        prefix = "Завтра" if target > ctx.today else "Утром"
        if not items:
            if not opts.get("say_when_empty", True):
                return []
            return [Segment(f"{prefix} никаких занятий — выходной, целый день для игр!", pause=0.9)]
        wd = WEEKDAYS[target.weekday()]
        segs = [Segment(f"{prefix} {wd}, {date_words(target)}. Вот что по плану.", pause=0.4)]
        segs += [_format_item(i, bring_prefix="Приготовь с вечера") for i in items]
        segs[-1].pause = 0.9
        return segs

    all_items = items_for_date(ctx.config, ctx.today)
    completed, items = split_by_time(all_items, ctx.now.time())
    ctx.extra["schedule"] = {
        "mode": "today",
        "target_date": ctx.today.isoformat(),
        "completed": completed,
        "remaining": items,
    }
    if not items:
        if not opts.get("say_when_empty", True):
            return []
        if completed:
            return [Segment(ctx.pick([
                "На сегодня все занятия уже закончились — можно отдыхать и играть!",
                "Все дела на сегодня уже позади, свободное время!",
            ]), pause=0.9)]
        return [Segment(ctx.pick([
            "Сегодня никаких занятий — целый день для игр!",
            "Сегодня у тебя свободный день!",
        ]), pause=0.9)]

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
    segs = [Segment(intro, pause=0.4)] + [_format_item(i) for i in items]
    segs[-1].pause = 0.9
    return segs
