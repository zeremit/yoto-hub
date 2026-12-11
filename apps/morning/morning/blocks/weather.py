"""Weather from Open-Meteo (free, no API key) + clothing advice."""

from __future__ import annotations

import logging

from morning.blocks import block
from morning.blocks.schedule import has_kindergarten
from morning.core import Context, Segment
from yoto_common.ru_text import temperature_words

log = logging.getLogger(__name__)

RAIN = set(range(51, 68)) | {80, 81, 82}
SNOW = set(range(71, 78)) | {85, 86}
STORM = {95, 96, 99}


def describe(code: int) -> str:
    if code == 0:
        return "На небе ясно, будет солнышко."
    if code in (1, 2):
        return "Немного облачно, но солнышко будет выглядывать."
    if code == 3:
        return "Сегодня пасмурно."
    if code in (45, 48):
        return "На улице туман."
    if code in STORM:
        return "Может быть гроза."
    if code in SNOW:
        return "Может пойти снег!"
    if code in RAIN:
        return "Может пойти дождик."
    return ""


def clothes(temp: float, code: int, rain_prob: float, t_max: float,
            kindergarten: bool = True) -> list[str]:
    tips: list[str] = []
    if temp <= -5:
        tips.append("Очень холодно! Надень тёплый комбинезон, шапку, шарф и варежки.")
    elif temp <= 5:
        tips.append("Надень тёплую куртку, шапку и варежки.")
    elif temp <= 12:
        tips.append("Надень куртку и шапку.")
    elif temp <= 18:
        tips.append("Хватит кофты или лёгкой куртки.")
    else:
        tips.append("Тепло, можно в футболке.")
        if t_max >= 25:
            tips.append("И не забудь панамку!")

    if code in SNOW:
        if temp > 1:
            tips.append("Может быть мокрый снег — лучше надеть непромокаемые сапоги.")
        elif kindergarten:
            tips.append("Может, после садика получится слепить снеговика!")
        else:
            tips.append("Можно пойти гулять и слепить снеговика!")
    elif code in RAIN or rain_prob >= 50:
        tips.append("Возьми резиновые сапоги и дождевик.")
    return tips


@block("weather")
def weather(ctx: Context, opts: dict) -> list[Segment]:
    loc = ctx.config.get("location", {})
    params = {
        "latitude": loc.get("latitude", 52.2297),
        "longitude": loc.get("longitude", 21.0122),
        "current": "temperature_2m,weather_code",
        "daily": "temperature_2m_max,precipitation_probability_max,weather_code",
        "timezone": ctx.config.get("timezone", "Europe/Warsaw"),
        "forecast_days": 1,
    }
    try:
        r = ctx.http.get("https://api.open-meteo.com/v1/forecast", params=params, timeout=10)
        r.raise_for_status()
        data = r.json()
        temp = float(data["current"]["temperature_2m"])
        code_now = int(data["current"]["weather_code"])
        t_max = float(data["daily"]["temperature_2m_max"][0])
        code_day = int(data["daily"]["weather_code"][0])
        rain_prob = float(data["daily"]["precipitation_probability_max"][0] or 0)
    except Exception as e:  # network down, API change, ...
        log.warning("Weather unavailable: %s", e)
        return []

    city = loc.get("name_prepositional", "Варшаве")
    intro = ctx.pick([
        f"Посмотрим, какая погода в {city}.",
        "Что там за окном?",
        "А теперь — погода!",
    ])
    text = f"{intro} Сейчас на улице {temperature_words(temp)}."
    if round(t_max) != round(temp):
        text += f" А днём будет {temperature_words(t_max)}."
    desc = describe(code_day if code_day != code_now else code_now)
    if desc:
        text += " " + desc

    segs = [Segment(text, pause=0.4)]
    segs.append(Segment(
        " ".join(clothes(temp, code_day, rain_prob, t_max, kindergarten=has_kindergarten(ctx))),
        pause=0.9,
    ))
    ctx.extra["weather"] = {"temp": temp, "t_max": t_max, "code": code_day, "rain_prob": rain_prob}
    return segs
