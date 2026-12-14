"""Weather from Open-Meteo (free, no API key) + clothing advice."""

from __future__ import annotations

import logging

from digest.blocks import block
from digest.blocks.schedule import has_kindergarten
from digest.core import Context, Segment
from yoto_common import request_with_retry
from yoto_common.metrics import WEATHER_REQUESTS
from yoto_common.ru_text import temperature_words

log = logging.getLogger(__name__)

RAIN = set(range(51, 68)) | {80, 81, 82}
SNOW = set(range(71, 78)) | {85, 86}
STORM = {95, 96, 99}


def describe(code: int, tomorrow: bool = False) -> str:
    if code == 0:
        return "Завтра будет солнечно и ясно." if tomorrow else "На небе ясно, будет солнышко."
    if code in (1, 2):
        return "Немного облачно, но солнышко будет выглядывать."
    if code == 3:
        return "Завтра будет пасмурно." if tomorrow else "Сегодня пасмурно."
    if code in (45, 48):
        return "Возможен туман." if tomorrow else "На улице туман."
    if code in STORM:
        return "Может быть гроза."
    if code in SNOW:
        return "Может пойти снег!"
    if code in RAIN:
        return "Может пойти дождик."
    return ""


def clothes(temp: float, code: int, rain_prob: float, t_max: float,
            kindergarten: bool = True, tomorrow: bool = False) -> list[str]:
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
    return tips


@block("weather")
def weather(ctx: Context, opts: dict) -> list[Segment]:
    loc = ctx.config.get("location", {})
    params = {
        "latitude": loc.get("latitude", 52.2297),
        "longitude": loc.get("longitude", 21.0122),
        "current": "temperature_2m,weather_code",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code",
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
            when = "завтра" if ctx.target_date > ctx.today else "утром"
            text = f"Посмотрим, какая погода будет {when} в {city}."
            if round(t_min) != round(t_max):
                text += f" Утром {temperature_words(t_min)}, а днём {temperature_words(t_max)}."
            else:
                text += f" Будет {temperature_words(t_max)}."
            desc = describe(code_day, tomorrow=True)
            if desc:
                text += " " + desc
            tips = clothes(t_min, code_day, rain_prob, t_max, kindergarten=False, tomorrow=True)
            ctx.extra["weather"] = {
                "mode": "forecast", "target_date": ctx.target_date.isoformat(),
                "t_min": t_min, "t_max": t_max, "code": code_day, "rain_prob": rain_prob,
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
    desc = describe(code_day if (dp == "morning" and code_day != code_now) else code_now)
    if desc:
        text += " " + desc

    kg_tip = dp == "morning" and has_kindergarten(ctx)
    tips = clothes(temp, code_day if dp == "morning" else code_now, rain_prob, t_max, kindergarten=kg_tip)
    ctx.extra["weather"] = {
        "mode": "current", "temp": temp, "t_max": t_max, "code": code_now, "rain_prob": rain_prob,
    }
    return [Segment(text, pause=0.4), Segment(" ".join(tips), pause=0.9)]
