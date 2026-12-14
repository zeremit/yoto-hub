from __future__ import annotations

import datetime as dt
import random
from zoneinfo import ZoneInfo

import httpx
import pytest

from digest.blocks.countdown import countdown, next_occurrence
from digest.blocks.greeting import greeting
from digest.blocks.polish_word import polish_word
from digest.blocks.schedule import has_kindergarten, items_for_today, schedule
from digest.blocks.weather import clothes, weather
from digest.core import Context
from digest.episode import build_segments, fallback_segments

TZ = ZoneInfo("Europe/Warsaw")


def make_ctx(day: dt.date, config: dict, http: httpx.Client | None = None,
             hhmm: str = "07:30") -> Context:
    h, m = map(int, hhmm.split(":"))
    now = dt.datetime.combine(day, dt.time(h, m), tzinfo=TZ)
    return Context(today=day, now=now, config=config, rng=random.Random(day.toordinal()),
                   http=http or httpx.Client())


SCHEDULE = {
    "schedule": {
        "weekly": {
            "tuesday": [
                {"time": "16:00", "title": "логопед", "who": "Анна", "bring": "тетрадку"},
                {"time": "08:30", "title": "садик"},
            ],
        },
        "dates": {
            "2026-12-15": [{"title": "в гости к бабушке"}],
            "2026-12-22": {"replace": True, "items": [{"title": "садика нет"}]},
        },
    }
}


# --- schedule ---------------------------------------------------------------
def test_schedule_weekly_sorted_plus_one_off():
    items = items_for_today(make_ctx(dt.date(2026, 12, 15), SCHEDULE), {})  # Tuesday
    assert [i["title"] for i in items] == ["в гости к бабушке", "садик", "логопед"]


def test_schedule_replace():
    items = items_for_today(make_ctx(dt.date(2026, 12, 22), SCHEDULE), {})  # Tuesday, replaced
    assert [i["title"] for i in items] == ["садика нет"]


def test_schedule_text():
    segs = schedule(make_ctx(dt.date(2026, 12, 8), SCHEDULE), {})  # plain Tuesday
    text = " ".join(s.text for s in segs)
    assert "В восемь тридцать — садик." in text
    assert "В четыре часа дня — логопед, Анна. Не забудь взять тетрадку." in text


def test_schedule_empty_day():
    segs = schedule(make_ctx(dt.date(2026, 12, 13), SCHEDULE), {})  # Sunday
    assert len(segs) == 1
    assert "свободный" in segs[0].text or "игр" in segs[0].text
    assert schedule(make_ctx(dt.date(2026, 12, 13), SCHEDULE), {"say_when_empty": False}) == []


def test_schedule_filters_passed_events_and_shows_tomorrow_at_night():
    tue = dt.date(2026, 12, 8)  # 08:30 садик, 16:00 логопед
    midday = " ".join(s.text for s in schedule(make_ctx(tue, SCHEDULE, hhmm="13:00"), {}))
    assert "садик" not in midday and "логопед" in midday

    after = " ".join(s.text for s in schedule(make_ctx(tue, SCHEDULE, hhmm="18:00"), {}))
    assert "закончились" in after or "позади" in after

    # Monday night -> tomorrow (Tuesday) plan
    mon = dt.date(2026, 12, 7)
    night = " ".join(s.text for s in schedule(make_ctx(mon, SCHEDULE, hhmm="20:30"), {}))
    assert "Завтра вторник" in night
    assert "садик" in night and "Приготовь с вечера тетрадку" in night


def test_schedule_notify_days_advance_reminders():
    cfg = {
        "schedule": {
            "weekly": {},
            "dates": {
                "2026-12-24": [{"title": "бабушка с дедушкой приезжают в гости", "notify_days": 5}],
                "2026-12-20": [{"title": "утренник"}],  # default notify_days=0 -> no advance notice
            },
        }
    }
    # 6 days before Dec 24 -> too early, nothing
    txt_18 = " ".join(s.text for s in schedule(make_ctx(dt.date(2026, 12, 18), cfg, hhmm="10:00"), {}))
    assert "бабушка" not in txt_18 and "утренник" not in txt_18

    # 5 days before Dec 24 -> reminds
    txt_19 = " ".join(s.text for s in schedule(make_ctx(dt.date(2026, 12, 19), cfg, hhmm="10:00"), {}))
    assert "Через пять дней — бабушка с дедушкой приезжают в гости." in txt_19

    # 2 days before -> Послезавтра
    txt_22 = " ".join(s.text for s in schedule(make_ctx(dt.date(2026, 12, 22), cfg, hhmm="10:00"), {}))
    assert "Послезавтра — бабушка с дедушкой приезжают в гости." in txt_22

    # 1 day before daytime -> Завтра
    txt_23_day = " ".join(s.text for s in schedule(make_ctx(dt.date(2026, 12, 23), cfg, hhmm="14:00"), {}))
    assert "Завтра — бабушка с дедушкой приезжают в гости." in txt_23_day

    # Timed dated event includes hour in reminder
    timed_cfg = {"schedule": {"dates": {"2026-12-24": [{"time": "18:00", "title": "утренник", "notify_days": 3}]}}}
    txt_timed = " ".join(s.text for s in schedule(make_ctx(dt.date(2026, 12, 23), timed_cfg, hhmm="10:00"), {}))
    assert "Завтра в шесть часов вечера — утренник." in txt_timed

    # 1 day before at night -> target_date is Dec 24, so spoken in tomorrow's plan once (no duplicate)
    txt_23_night = " ".join(s.text for s in schedule(make_ctx(dt.date(2026, 12, 23), cfg, hhmm="20:30"), {}))
    assert txt_23_night.lower().count("бабушка с дедушкой") == 1


# --- countdown --------------------------------------------------------------
NY = {"countdown": {"window_days": 30, "events": [
    {"name": "Новый год", "name_gen": "Нового года", "date": "01-01"},
]}}


@pytest.mark.parametrize("day,expected", [
    (dt.date(2026, 12, 11), "До Нового года остался двадцать один день."),
    (dt.date(2026, 12, 14), "До Нового года осталось восемнадцать дней."),
    (dt.date(2026, 12, 31), "Завтра Новый год!"),
    (dt.date(2027, 1, 1), "Сегодня Новый год! Ура!"),
])
def test_countdown_phrases(day, expected):
    segs = countdown(make_ctx(day, NY), {})
    assert segs[0].text == expected


def test_countdown_outside_window():
    assert countdown(make_ctx(dt.date(2026, 11, 1), NY), {}) == []


def test_next_occurrence_wraps_year_and_one_off():
    assert next_occurrence("01-01", dt.date(2026, 12, 11)) == dt.date(2027, 1, 1)
    assert next_occurrence("2026-12-01", dt.date(2026, 12, 11)) is None


def test_countdown_per_event_window_overrides_global():
    cfg = {"countdown": {
        "window_days": 10,
        "events": [
            {"name": "Новый год", "name_gen": "Нового года", "date": "01-01", "window_days": 30},
            {"name": "Рождество", "name_gen": "Рождества", "date": "12-25"},  # uses global 10
        ],
    }}
    # Dec 10: NY is 22 days away (<= 30, included), Christmas is 15 days away (> 10, skipped)
    txt1 = " ".join(s.text for s in countdown(make_ctx(dt.date(2026, 12, 10), cfg), {}))
    assert "Нового года" in txt1 and "Рождества" not in txt1

    # Dec 16: both within window; Christmas is soonest (9 days)
    txt2 = " ".join(s.text for s in countdown(make_ctx(dt.date(2026, 12, 16), cfg), {}))
    assert "Рождества" in txt2 and "Нового года" in txt2


# --- weather ----------------------------------------------------------------
def fake_weather(temp=-6.0, t_max=-2.0, code=71, prob=10,
                 tomorrow_min=-10.0, tomorrow_max=-3.0, tomorrow_code=0):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.open-meteo.com"
        return httpx.Response(200, json={
            "current": {"temperature_2m": temp, "weather_code": code},
            "daily": {"temperature_2m_max": [t_max, tomorrow_max],
                      "temperature_2m_min": [temp, tomorrow_min],
                      "weather_code": [code, tomorrow_code],
                      "precipitation_probability_max": [prob, 0]},
        })
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_weather_block_with_mocked_api():
    ctx = make_ctx(dt.date(2026, 12, 11), {}, fake_weather())
    text = " ".join(s.text for s in weather(ctx, {}))
    assert "минус шесть градусов" in text
    assert "минус два градуса" in text
    assert "комбинезон" in text
    assert "снеговика" in text


def test_weather_block_survives_api_error():
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert weather(make_ctx(dt.date(2026, 12, 11), {}, client), {}) == []


def test_clothes_rain_vs_wet_snow():
    assert any("дождевик" in t for t in clothes(10, 61, 80, 12))
    cold_rain = " ".join(clothes(-4, 61, 80, 2, tomorrow=True))
    assert "зонтик" in cold_rain and "резиновые сапоги" not in cold_rain and "дождевик" not in cold_rain
    tips = clothes(3, 71, 80, 5)
    assert any("мокрый снег" in t for t in tips) and not any("дождевик" in t for t in tips)


def test_no_kindergarten_on_weekend_or_holiday():
    cfg = {"schedule": {
        "weekly": {"friday": [{"title": "садик"}]},
        "dates": {"2026-12-25": {"replace": True, "items": [{"title": "садика нет, праздник"}]}},
    }}
    assert has_kindergarten(make_ctx(dt.date(2026, 12, 11), cfg)) is True   # Friday
    assert has_kindergarten(make_ctx(dt.date(2026, 12, 12), cfg)) is False  # Saturday
    assert has_kindergarten(make_ctx(dt.date(2026, 12, 25), cfg)) is False  # holiday Friday

    sat_weather = " ".join(s.text for s in weather(make_ctx(dt.date(2026, 12, 12), cfg, fake_weather(temp=1.0, t_max=1.0)), {}))
    assert "снеговика" in sat_weather and "садик" not in sat_weather

    holiday_greeting = " ".join(s.text for s in greeting(make_ctx(dt.date(2026, 12, 25), cfg), {}))
    assert "садик" not in holiday_greeting

    sat_word = " ".join(s.text for s in polish_word(make_ctx(dt.date(2026, 12, 12), cfg), {}))
    assert "садик" not in sat_word


def test_data_files_are_valid_and_coprime():
    import math
    import re
    from pathlib import Path
    import yaml

    data_dir = Path(__file__).resolve().parents[1] / "digest/data"
    words = yaml.safe_load((data_dir / "polish_words.yaml").read_text("utf-8"))
    assert len(words) >= 100
    assert len({w["pl"] for w in words}) == len(words)
    for w in words:
        assert w["pl"] and w["ru"] and w["example_pl"] and w["example_ru"]
        assert "болит" not in w["ru"]
        assert not any(c.isdigit() for c in w["ru"] + w["example_ru"])
        assert not re.search(r"[A-Za-z]", w["ru"] + w["example_ru"])

    riddles = yaml.safe_load((data_dir / "riddles_ru.yaml").read_text("utf-8"))
    assert len(riddles) >= 100
    assert math.gcd(7, len(riddles)) == 1  # stride visits every riddle
    assert len({r["a"] for r in riddles}) == len(riddles)
    for r in riddles:
        assert r["q"] and r["a"]
        assert not any(c.isdigit() for c in r["a"])


def test_polish_word_morning_and_recap():
    opts = {"recap_in": ["day", "evening"]}
    morning_segs = polish_word(make_ctx(dt.date(2026, 12, 14), {}, hhmm="07:30"), opts)
    day_segs = polish_word(make_ctx(dt.date(2026, 12, 14), {}, hhmm="13:00"), opts)
    assert len(morning_segs) >= 6  # includes example
    assert len(day_segs) == 3       # short recap
    assert "Помнишь" in day_segs[0].text or "вспомним" in day_segs[0].text
    assert day_segs[1].text == morning_segs[1].text and day_segs[1].lang == "pl"


def test_block_dayparts_filter_in_episode():
    cfg = {
        "child": {"name": "Тима", "name_pl": "Tymek"},
        "blocks": [
            "greeting",
            {"type": "polish_word", "dayparts": ["morning", "day", "evening"], "recap_in": ["day", "evening"]},
            {"type": "riddle", "dayparts": ["morning"]},
            "goodbye",
        ],
    }
    d = dt.date(2026, 12, 14)
    m_blocks = {s.block for s in build_segments(cfg, dt.datetime(2026, 12, 14, 7, 30, tzinfo=TZ))}
    d_blocks = {s.block for s in build_segments(cfg, dt.datetime(2026, 12, 14, 13, 0, tzinfo=TZ))}
    n_blocks = {s.block for s in build_segments(cfg, dt.datetime(2026, 12, 14, 21, 0, tzinfo=TZ))}
    assert {"polish_word", "riddle"} <= m_blocks
    assert "polish_word" in d_blocks and "riddle" not in d_blocks
    assert "polish_word" not in n_blocks and "riddle" not in n_blocks


# --- episode ----------------------------------------------------------------
def test_weather_night_uses_tomorrow_forecast():
    ctx = make_ctx(dt.date(2026, 12, 11), {}, fake_weather(), hhmm="20:30")
    text = " ".join(s.text for s in weather(ctx, {}))
    assert "завтра" in text.lower()
    assert "минус десять градусов" in text and "минус три градуса" in text
    assert ctx.extra["weather"]["mode"] == "forecast"


def test_greeting_and_music_at_night(tmp_path):
    from digest.blocks.greeting import goodbye
    from digest.blocks.music import music

    music_dir = tmp_path / "m"
    music_dir.mkdir()
    (music_dir / "song.mp3").write_bytes(b"MP3")

    cfg = {"child": {"name": "Тима", "name_pl": "Tymek"}, "music": {"dir": str(music_dir)}}
    night_ctx = make_ctx(dt.date(2026, 12, 14), cfg, hhmm="21:00")
    assert "Dobry wieczór, Tymek!" in [s.text for s in greeting(night_ctx, {})]
    assert "Dobranoc!" in [s.text for s in goodbye(night_ctx, {})]
    assert music(night_ctx, {}) == []

    day_ctx = make_ctx(dt.date(2026, 12, 14), cfg, hhmm="14:00")
    assert "Добрый день" in greeting(day_ctx, {})[0].text
    assert len(music(day_ctx, {})) >= 1


def test_build_segments_is_deterministic_per_daypart(tmp_path):
    config = {**SCHEDULE, **NY, "child": {"name": "Тима", "name_pl": "Tymek"},
              "blocks": ["greeting", "schedule", "countdown", "polish_word", "riddle", "goodbye"]}
    now = dt.datetime(2026, 12, 15, 7, 30, tzinfo=TZ)
    a = [s.text for s in build_segments(config, now)]
    b = [s.text for s in build_segments(config, now.replace(hour=8, minute=0))]
    assert a == b
    assert any("Dzień dobry, Tymek!" == t for t in a)
    assert "Тима" in a[0]


def test_failing_block_is_skipped():
    config = {"blocks": ["greeting", "no_such_block", "goodbye"], "child": {"name": "Тима"}}
    segs = build_segments(config, dt.datetime(2026, 12, 15, 7, 30, tzinfo=TZ))
    assert segs and "Тима" in segs[0].text


def test_fallback_uses_name_or_custom_text():
    assert "Тима" in fallback_segments({"child": {"name": "Тима"}})[0].text
    assert fallback_segments({"fallback": {"text": "X"}})[0].text == "X"


def test_movable_holidays_in_schedule_and_countdown():
    cfg = {
        "schedule": {
            "weekly": {"thursday": [{"time": "08:30", "title": "садик"}]},
            "holidays": [
                {
                    "id": "catholic:boze_cialo",
                    "enabled": True,
                    "day_off": True,
                    "note": "Едем к бабушке!",
                    "countdown_days": 5,
                },
            ],
        },
        "countdown": {
            "window_days": 15,
            "events": [
                {"name": "католическая Пасха", "name_gen": "католической Пасхи", "date": "catholic:easter"},
                {"name": "православная Пасха", "name_gen": "православной Пасхи", "date": "orthodox:easter"},
            ],
        },
    }
    # Thursday 2026-06-04 is Boze Cialo: day_off replaces regular kindergarten, speaks note, and countdown does not duplicate day 0
    ctx_bc = make_ctx(dt.date(2026, 6, 4), cfg)
    assert has_kindergarten(ctx_bc) is False
    bc_text = " ".join(s.text for s in schedule(ctx_bc, {}))
    assert "садика нет" in bc_text and "Божьего Тела" in bc_text and "Едем к бабушке!" in bc_text
    assert countdown(ctx_bc, {}) == []

    # 2026-06-02 (2 days before Boze Cialo): holiday countdown_days fires in countdown block cleanly
    cd_bc = " ".join(s.text for s in countdown(make_ctx(dt.date(2026, 6, 2), cfg), {}))
    assert "До праздника Божьего Тела осталось два дня." == cd_bc

    # Countdown before Easter 2026-04-05 (Catholic) and 2026-04-12 (Orthodox)
    cd_text = " ".join(s.text for s in countdown(make_ctx(dt.date(2026, 4, 2), cfg), {}))
    assert "три дня" in cd_text and "десять дней" in cd_text

    # After 2026 Catholic Easter passes, it automatically rolls forward to 2027-03-28 (out of 15d window)
    assert countdown(make_ctx(dt.date(2026, 4, 6), cfg), {"max_items": 2})[0].text.startswith("До православной Пасхи")


def _fake_hourly_weather(day: dt.date, *, current_temp: float = 8.0, current_code: int = 1,
                         t_max: float = 10.0, t_min: float = 4.0,
                         tomorrow_min: float = 2.0, tomorrow_max: float = 7.0,
                         tomorrow_daily_code: int = 45,
                         overrides: dict[tuple[dt.date, int], tuple[int, float, float, float]] | None = None):
    overrides = overrides or {}
    times, codes, probs, gusts, temps = [], [], [], [], []
    for d in (day, day + dt.timedelta(days=1)):
        for h in range(24):
            times.append(f"{d.isoformat()}T{h:02d}:00")
            c, p, g, tp = overrides.get((d, h), (1, 0.0, 10.0, current_temp))
            codes.append(c)
            probs.append(p)
            gusts.append(g)
            temps.append(tp)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "current": {"temperature_2m": current_temp, "weather_code": current_code},
            "daily": {
                "temperature_2m_max": [t_max, tomorrow_max],
                "temperature_2m_min": [t_min, tomorrow_min],
                "weather_code": [current_code, tomorrow_daily_code],
                "precipitation_probability_max": [80, 70],
            },
            "hourly": {
                "time": times,
                "weather_code": codes,
                "precipitation_probability": probs,
                "wind_gusts_10m": gusts,
                "temperature_2m": temps,
            },
        })

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_hourly_weather_timing_waking_hours_and_wind():
    day = dt.date(2026, 12, 15)
    # Rain ONLY at 02:00..03:00 (night) must be ignored in waking window 07:00..21:00
    night_only = _fake_hourly_weather(day, overrides={
        (day, 2): (61, 90.0, 10.0, 6.0),
        (day, 3): (61, 90.0, 10.0, 6.0),
    })
    txt_dry = " ".join(s.text for s in weather(make_ctx(day, {}, night_only, hhmm="07:30"), {}))
    assert "дожд" not in txt_dry and "резиновые сапоги" not in txt_dry

    # Rain later today from 16:00 to 18:00 -> morning digest gives exact hour range in words (no digits)
    afternoon_rain = _fake_hourly_weather(day, overrides={
        (day, 16): (61, 80.0, 15.0, 8.0),
        (day, 17): (61, 85.0, 15.0, 8.0),
        (day, 18): (61, 70.0, 15.0, 8.0),
    })
    ctx_rain = make_ctx(day, {}, afternoon_rain, hhmm="07:30")
    txt_rain = " ".join(s.text for s in weather(ctx_rain, {}))
    assert not any(c.isdigit() for c in txt_rain)
    assert "четырёх часов дня" in txt_rain and "шести часов вечера" in txt_rain
    assert "дождик" in txt_rain and "дождевик" in txt_rain
    assert ctx_rain.extra["weather"]["phenomena"][0]["start"] == 16

    # Night forecast for tomorrow: morning fog at 08:00 + afternoon wind gusts at 14:00..15:00
    tomorrow = day + dt.timedelta(days=1)
    tmr_client = _fake_hourly_weather(day, overrides={
        (tomorrow, 8): (45, 0.0, 10.0, 2.0),
        (tomorrow, 14): (3, 10.0, 52.0, 5.0),
        (tomorrow, 15): (3, 10.0, 48.0, 5.0),
    })
    txt_tmr = " ".join(s.text for s in weather(make_ctx(day, {}, tmr_client, hhmm="20:30"), {}))
    assert not any(c.isdigit() for c in txt_tmr)
    assert "восьми часов утра" in txt_tmr and "туман" in txt_tmr
    assert "с двух до трёх часов дня" in txt_tmr and "сильный ветер" in txt_tmr and "капюшоном" in txt_tmr

    # Ongoing snow at 07:30..09:00 -> "Сейчас идёт снег, примерно до десяти часов утра"
    ongoing_snow = _fake_hourly_weather(day, current_temp=-2.0, current_code=71, t_max=-1.0, overrides={
        (day, 7): (71, 80.0, 10.0, -2.0),
        (day, 8): (71, 80.0, 10.0, -2.0),
        (day, 9): (71, 80.0, 10.0, -2.0),
    })
    txt_snow = " ".join(s.text for s in weather(make_ctx(day, {}, ongoing_snow, hhmm="07:30"), {}))
    assert "Сейчас идёт снег" in txt_snow and "десяти часов утра" in txt_snow
    assert txt_snow.lower().count("снег") >= 1 and "может пойти снег" not in txt_snow
