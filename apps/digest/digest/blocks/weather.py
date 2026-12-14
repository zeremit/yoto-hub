"""Weather from Open-Meteo (free, no API key) + clothing advice."""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any, Optional

from digest.blocks import block
from digest.blocks.schedule import has_kindergarten
from digest.core import Context, Segment
from yoto_common import request_with_retry
from yoto_common.metrics import WEATHER_REQUESTS
from yoto_common.ru_text import hour_gen_words, hour_range_words, temperature_words

log = logging.getLogger(__name__)

RAIN = set(range(51, 68)) | {80, 81, 82}
SNOW = set(range(71, 78)) | {85, 86}
STORM = {95, 96, 99}
FOG = {45, 48}

ACTIVE_START_HOUR = 7
ACTIVE_END_HOUR = 21
WIND_GUST_KMH = 45.0
PRECIP_PROB_THRESHOLD = 50.0

_PHENOMENON_ORDER = ("storm", "snow", "rain", "fog", "wind")
_PHENOMENON_TEXT = {
    "storm": ("гроза", "может быть гроза"),
    "snow": ("идёт снег", "может пойти снег"),
    "rain": ("идёт дождик", "может пойти дождик"),
    "fog": ("туман", "возможен туман"),
    "wind": ("сильный ветер", "ожидается сильный ветер"),
}


def describe(code: int, tomorrow: bool = False) -> str:
    if code == 0:
        return "Завтра будет солнечно и ясно." if tomorrow else "На небе ясно, будет солнышко."
    if code in (1, 2):
        return "Немного облачно, но солнышко будет выглядывать."
    if code == 3:
        return "Завтра будет пасмурно." if tomorrow else "Сегодня пасмурно."
    if code in FOG:
        return "Возможен туман." if tomorrow else "На улице туман."
    if code in STORM:
        return "Может быть гроза."
    if code in SNOW:
        return "Может пойти снег!"
    if code in RAIN:
        return "Может пойти дождик."
    return ""


def _primary_span(hours: list[int]) -> list[int]:
    """Merge <=1h gaps and return the earliest contiguous span of hours."""
    if not hours:
        return []
    spans: list[list[int]] = [[hours[0]]]
    for h in hours[1:]:
        if h - spans[-1][-1] <= 2:
            spans[-1].append(h)
        else:
            spans.append([h])
    return spans[0]


def analyze_hourly(data: dict[str, Any], target_date: dt.date, *,
                   min_hour: int = ACTIVE_START_HOUR,
                   fallback_temp: float = 0.0) -> Optional[dict[str, Any]]:
    """Inspect Open-Meteo `hourly` for active hours (`07:00–21:00`, >= `min_hour`)."""
    hourly = data.get("hourly")
    if not isinstance(hourly, dict) or not hourly.get("time"):
        return None
    times = hourly.get("time") or []
    codes = hourly.get("weather_code") or []
    probs = hourly.get("precipitation_probability") or []
    gusts = hourly.get("wind_gusts_10m") or []
    temps = hourly.get("temperature_2m") or []

    lo = max(ACTIVE_START_HOUR, min_hour)
    if lo > ACTIVE_END_HOUR:
        return {"phenomena": [], "has_rain": False, "has_snow": False, "has_wind": False}

    buckets: dict[str, list[int]] = {k: [] for k in _PHENOMENON_ORDER}
    window_slots = 0
    for idx, raw_t in enumerate(times):
        try:
            slot = dt.datetime.fromisoformat(str(raw_t))
        except ValueError:
            continue
        if slot.date() != target_date or not (lo <= slot.hour <= ACTIVE_END_HOUR):
            continue
        window_slots += 1
        code = int(codes[idx]) if idx < len(codes) and codes[idx] is not None else 0
        prob = float(probs[idx]) if idx < len(probs) and probs[idx] is not None else 0.0
        gust = float(gusts[idx]) if idx < len(gusts) and gusts[idx] is not None else 0.0
        h_temp = float(temps[idx]) if idx < len(temps) and temps[idx] is not None else fallback_temp

        if code in STORM:
            buckets["storm"].append(slot.hour)
        elif code in SNOW or (code not in RAIN and prob >= PRECIP_PROB_THRESHOLD and h_temp <= 0):
            buckets["snow"].append(slot.hour)
        elif code in RAIN or (prob >= PRECIP_PROB_THRESHOLD and h_temp > 0):
            buckets["rain"].append(slot.hour)
        if code in FOG:
            buckets["fog"].append(slot.hour)
        if gust >= WIND_GUST_KMH:
            buckets["wind"].append(slot.hour)

    phenomena: list[dict[str, Any]] = []
    for kind in _PHENOMENON_ORDER:
        span = _primary_span(sorted(set(buckets[kind])))
        if not span:
            continue
        all_day = window_slots > 0 and len(span) >= max(6, int(window_slots * 0.75))
        phenomena.append({
            "kind": kind,
            "start": span[0],
            "end": span[-1],
            "hours": span,
            "all_day": all_day,
        })
    return {
        "phenomena": phenomena[:2],
        "has_rain": bool(buckets["rain"] or buckets["storm"]),
        "has_snow": bool(buckets["snow"]),
        "has_wind": bool(buckets["wind"]),
    }


def format_phenomena(phenomena: list[dict[str, Any]], *, min_hour: int, tomorrow: bool) -> list[str]:
    lines: list[str] = []
    for p in phenomena:
        now_phrase, future_phrase = _PHENOMENON_TEXT[p["kind"]]
        if not tomorrow and p["start"] <= min_hour:
            if p["all_day"] or p["end"] >= ACTIVE_END_HOUR:
                lines.append(f"Сейчас {now_phrase}, и это почти до вечера.")
            else:
                until_h = min(ACTIVE_END_HOUR + 1, p["end"] + 1)
                lines.append(f"Сейчас {now_phrase}, примерно до {hour_gen_words(until_h)}.")
        elif p["all_day"]:
            prefix = "Завтра " if tomorrow else ""
            lines.append(f"{prefix}{'почти' if tomorrow else 'Почти'} весь день {future_phrase}.")
        else:
            when = hour_range_words(p["start"], p["end"])
            if tomorrow:
                lines.append(f"Завтра {when} {future_phrase}.")
            else:
                lines.append(f"{when[0].upper() + when[1:]} {future_phrase}.")
    return lines


def clothes(temp: float, code: int, rain_prob: float, t_max: float,
            kindergarten: bool = True, tomorrow: bool = False, wind: bool = False) -> list[str]:
    tips: list[str] = []
    if temp <= -5:
        tips.append("Очень холодно! Нужен тёплый комбинезон, шапка, шарф и варежки."
                    if tomorrow else "Очень холодно! Надень тёплый комбинезон, шапку, шарф и варежки.")
    elif temp <= 5:
        tips.append("Приготовь тёплую куртку, шапку и варежки."
                    if tomorrow else "Надень тёплую куртку, шапку и варежки.")
    elif temp <= 12:
        tips.append("Приготовь куртку и шапку." if tomorrow else "Надень куртку и шапку.")
    elif temp <= 18:
        tips.append("Хватит кофты или лёгкой куртки.")
    else:
        tips.append("Тепло, можно в футболке.")
        if t_max >= 25:
            tips.append("И не забудь панамку!")

    if code in SNOW:
        if temp > 1:
            tips.append("Может быть мокрый снег — лучше надеть непромокаемые сапоги.")
        elif tomorrow:
            tips.append("Если выпадет снег, завтра можно будет слепить снеговика!")
        elif kindergarten:
            tips.append("Может, после садика получится слепить снеговика!")
        else:
            tips.append("Можно пойти гулять и слепить снеговика!")
    elif code in RAIN or rain_prob >= 50:
        if temp <= 4:
            tips.append("Возьми зонтик и непромокаемую обувь."
                        if not tomorrow else "Приготовь зонтик и непромокаемую обувь.")
        else:
            tips.append("Пригодятся резиновые сапоги и дождевик."
                        if tomorrow else "Возьми резиновые сапоги и дождевик.")
    if wind:
        tips.append("Пригодится куртка с капюшоном — будет ветрено!")
    return tips


@block("weather")
def weather(ctx: Context, opts: dict) -> list[Segment]:
    loc = ctx.config.get("location", {})
    params = {
        "latitude": loc.get("latitude", 52.2297),
        "longitude": loc.get("longitude", 21.0122),
        "current": "temperature_2m,weather_code",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code",
        "hourly": "weather_code,precipitation_probability,wind_gusts_10m,temperature_2m",
        "timezone": ctx.config.get("timezone", "Europe/Warsaw"),
        "forecast_days": 2,
    }
    try:
        r = request_with_retry(
            lambda: ctx.http.get("https://api.open-meteo.com/v1/forecast", params=params, timeout=10),
            retries=2,
            backoff=(0.5, 1.5),
            label="Open-Meteo",
        )
        data = r.json()
        dp = ctx.daypart
        city = loc.get("name_prepositional", "Варшаве")
        daily = data["daily"]

        if dp == "night":
            idx = 1 if ctx.target_date > ctx.today and len(daily["weather_code"]) > 1 else 0
            t_min = float(daily["temperature_2m_min"][idx])
            t_max = float(daily["temperature_2m_max"][idx])
            code_day = int(daily["weather_code"][idx])
            rain_prob = float(daily["precipitation_probability_max"][idx] or 0)
            hourly_info = analyze_hourly(data, ctx.target_date, min_hour=ACTIVE_START_HOUR, fallback_temp=t_min)
            when = "завтра" if ctx.target_date > ctx.today else "утром"
            text = f"Посмотрим, какая погода будет {when} в {city}."
            if round(t_min) != round(t_max):
                text += f" Утром {temperature_words(t_min)}, а днём {temperature_words(t_max)}."
            else:
                text += f" Будет {temperature_words(t_max)}."
            if hourly_info is not None:
                if code_day not in (RAIN | SNOW | STORM | FOG):
                    desc = describe(code_day, tomorrow=True)
                    if desc:
                        text += " " + desc
                phen_lines = format_phenomena(hourly_info["phenomena"], min_hour=ACTIVE_START_HOUR, tomorrow=True)
                if phen_lines:
                    text += " " + " ".join(phen_lines)
                eff_code = 71 if hourly_info["has_snow"] else (61 if hourly_info["has_rain"] else 0)
                eff_prob = 80.0 if (hourly_info["has_rain"] or hourly_info["has_snow"]) else 0.0
                tips = clothes(t_min, eff_code, eff_prob, t_max, kindergarten=False, tomorrow=True, wind=hourly_info["has_wind"])
                phenomena = hourly_info["phenomena"]
            else:
                desc = describe(code_day, tomorrow=True)
                if desc:
                    text += " " + desc
                tips = clothes(t_min, code_day, rain_prob, t_max, kindergarten=False, tomorrow=True)
                phenomena = []
            ctx.extra["weather"] = {
                "mode": "forecast", "target_date": ctx.target_date.isoformat(),
                "t_min": t_min, "t_max": t_max, "code": code_day, "rain_prob": rain_prob,
                "phenomena": phenomena,
            }
            log.info("Weather fetched (forecast %s): %.1f..%.1f°C, code=%d, rain=%.0f%%",
                     ctx.target_date.isoformat(), t_min, t_max, code_day, rain_prob)
            WEATHER_REQUESTS.labels("digest", "ok").inc()
            return [Segment(text, pause=0.4), Segment(" ".join(tips), pause=0.9)]

        temp = float(data["current"]["temperature_2m"])
        code_now = int(data["current"]["weather_code"])
        t_max = float(daily["temperature_2m_max"][0])
        code_day = int(daily["weather_code"][0])
        rain_prob = float(daily["precipitation_probability_max"][0] or 0)
        min_hour = max(ACTIVE_START_HOUR, ctx.now.hour)
        hourly_info = analyze_hourly(data, ctx.today, min_hour=min_hour, fallback_temp=temp)
        log.info("Weather fetched (current): %.1f°C (max %.1f°C), code=%d, rain=%.0f%%",
                 temp, t_max, code_now, rain_prob)
        WEATHER_REQUESTS.labels("digest", "ok").inc()
    except Exception as e:
        log.warning("Weather unavailable: %s", e)
        WEATHER_REQUESTS.labels("digest", "error").inc()
        return []

    intro = ctx.pick([
        f"Посмотрим, какая погода в {city}.",
        "Что там за окном?",
        "А теперь — погода!",
    ])
    text = f"{intro} Сейчас на улице {temperature_words(temp)}."
    if dp == "morning" and round(t_max) != round(temp):
        text += f" А днём будет {temperature_words(t_max)}."

    kg_tip = dp == "morning" and has_kindergarten(ctx)
    if hourly_info is not None:
        ongoing_precip = any(
            p["start"] <= min_hour and p["kind"] in ("storm", "snow", "rain", "fog")
            for p in hourly_info["phenomena"]
        )
        if not (ongoing_precip and code_now in (RAIN | SNOW | STORM | FOG)):
            desc = describe(code_now)
            if desc:
                text += " " + desc
        phen_lines = format_phenomena(hourly_info["phenomena"], min_hour=min_hour, tomorrow=False)
        if phen_lines:
            text += " " + " ".join(phen_lines)
        eff_code = 71 if hourly_info["has_snow"] else (61 if hourly_info["has_rain"] else 0)
        eff_prob = 80.0 if (hourly_info["has_rain"] or hourly_info["has_snow"]) else 0.0
        tips = clothes(temp, eff_code, eff_prob, t_max, kindergarten=kg_tip, wind=hourly_info["has_wind"])
        phenomena = hourly_info["phenomena"]
    else:
        desc = describe(code_day if (dp == "morning" and code_day != code_now) else code_now)
        if desc:
            text += " " + desc
        tips = clothes(temp, code_day if dp == "morning" else code_now, rain_prob, t_max, kindergarten=kg_tip)
        phenomena = []

    ctx.extra["weather"] = {
        "mode": "current", "temp": temp, "t_max": t_max, "code": code_now, "rain_prob": rain_prob,
        "phenomena": phenomena,
    }
    return [Segment(text, pause=0.4), Segment(" ".join(tips), pause=0.9)]
