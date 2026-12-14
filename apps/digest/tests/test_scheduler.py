import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from digest.scheduler import (
    RenderCfg,
    RenderMeta,
    active_config_digest,
    choose_file,
    next_render_at,
    render_due,
)

TZ = ZoneInfo("Europe/Warsaw")
CFG = RenderCfg()  # 05:30 daily, window 06:00-10:00 every 20 min, daytime 10:00-22:00 every 60 min
DAY = dt.date(2026, 12, 15)


def at(hhmm: str, day: dt.date = DAY) -> dt.datetime:
    h, m = map(int, hhmm.split(":"))
    return dt.datetime.combine(day, dt.time(h, m), tzinfo=TZ)


def meta(hhmm: str, day: dt.date = DAY, mtime: float = 100.0,
         daypart: str = "", schedule_key: str = "") -> RenderMeta:
    return RenderMeta(rendered_at=at(hhmm, day).isoformat(), render_seconds=1.0,
                      config_mtime=mtime, daypart=daypart, schedule_key=schedule_key)


def test_config_parsing():
    cfg = RenderCfg.from_config({"render": {
        "daily_at": "05:00",
        "window": {"start": "06:30", "every_minutes": 15},
        "outside_window_minutes": 45,
        "daytime_end": "21:30",
        "stale_behavior": "yesterday",
        "cache_days": 30,
    }})
    assert cfg.daily_at == dt.time(5, 0)
    assert cfg.window_start == dt.time(6, 30)
    assert cfg.window_end == dt.time(10, 0)
    assert cfg.every_minutes == 15
    assert cfg.outside_window_minutes == 45
    assert cfg.daytime_end == dt.time(21, 30)
    assert cfg.stale_behavior == "yesterday"
    assert cfg.cache_days == 30


@pytest.mark.parametrize("now,last,mtime,exists,expected", [
    ("07:00", None, 100, True, "missing"),
    ("07:00", "06:50", 100, False, "missing"),
    ("00:01", ("23:50", -1), 100, True, "new_day"),
    ("03:00", "02:00", 200, True, "config"),
    ("05:30", "00:01", 100, True, "daily"),
    ("05:29", "00:01", 100, True, None),
    ("06:00", "05:30", 100, True, "window"),
    ("06:10", "06:00", 100, True, None),
    ("06:20", "06:00", 100, True, "window"),
    ("09:59", "09:39", 100, True, "window"),
    ("09:59", "09:40", 100, True, None),
    ("10:00", "09:50", 100, True, None),
    ("14:00", "13:30", 100, True, None),
    ("14:00", "12:59", 100, True, "interval"),
    ("22:00", "20:05", 100, True, None),  # past daytime_end
])
def test_render_due(now, last, mtime, exists, expected):
    if isinstance(last, tuple):
        last_meta = meta(last[0], DAY + dt.timedelta(days=last[1]))
    else:
        last_meta = meta(last) if last else None
    assert render_due(at(now), last_meta, mtime, CFG, exists) == expected


def test_render_due_on_daypart_and_schedule_change():
    m = meta("08:00", daypart="morning", schedule_key="k1")
    assert render_due(at("08:10"), m, 100, CFG, daypart="morning", schedule_key="k1") is None
    assert render_due(at("08:31"), m, 100, CFG, daypart="morning", schedule_key="k2") == "schedule"
    assert render_due(at("12:01"), m, 100, CFG, daypart="day", schedule_key="k2") == "daypart"
    assert render_due(at("08:10"), m, 100, CFG, daypart="morning", schedule_key="k1", config_version=1) == "config"


@pytest.mark.parametrize("now,last,expected", [
    ("03:00", "00:01", "05:00"),
    ("05:45", "05:30", "06:00"),
    ("07:05", "07:00", "07:20"),
    ("09:55", "09:40", "10:40"),
    ("11:30", "11:10", "12:00"),  # daypart boundary beats 12:10 interval
    ("20:10", "20:00", "21:00"),
    ("22:10", "22:00", "00:00+1"),
])
def test_next_render_at(now, last, expected):
    hhmm, _, plus = expected.partition("+")
    day = DAY + dt.timedelta(days=int(plus or 0))
    assert next_render_at(at(now), meta(last), CFG) == at(hhmm, day)


def test_next_render_at_respects_next_event():
    assert next_render_at(at("17:45"), meta("17:30"), CFG, next_event=at("18:00")) == at("18:00")


def test_choose_file():
    fresh, stale = meta("06:00"), meta("06:00", DAY - dt.timedelta(days=1))
    assert choose_file(DAY, fresh, CFG, True, True) == "episode"
    assert choose_file(DAY, stale, CFG, True, True) == "fallback"
    assert choose_file(DAY, None, CFG, False, True) == "fallback"
    assert choose_file(DAY, None, CFG, False, False) is None
    assert choose_file(DAY, stale, CFG, True, False) == "episode"
    assert choose_file(DAY, stale, RenderCfg(stale_behavior="yesterday"), True, True) == "episode"


def test_meta_roundtrip_and_backward_compat(tmp_path):
    m = meta("06:00", daypart="morning", schedule_key="abc")
    m.save(tmp_path / "meta.json")
    assert RenderMeta.load(tmp_path / "meta.json") == m
    # Old meta.json without daypart/schedule_key loads cleanly
    (tmp_path / "old.json").write_text('{"rendered_at":"2026-12-15T06:00:00+01:00","render_seconds":1.0,"config_mtime":1.0,"extra_field":1}')
    loaded = RenderMeta.load(tmp_path / "old.json")
    assert loaded is not None and loaded.daypart == ""
    assert RenderMeta.load(tmp_path / "missing.json") is None


def test_active_config_digest_ignores_future_and_ui_edits():
    # DAY = 2026-12-15 (Tuesday)
    base = {
        "child": {"name": "Тима"},
        "writer": {"provider": "llm", "llm": {"rewrite_weather": True}},
        "llm": {"provider": "gemini", "gemini": {"model": "gemini-3.5-flash-lite"}, "openai": {"model": "gpt-4o-mini"}},
        "tts": {"provider": "google", "google": {"speaking_rate": 0.95}, "piper": {"length_scale": 1.1}},
        "admin": {"models": {"gemini": ["gemini-3.5-flash-lite"]}},
        "render": {"cache_days": 14},
        "schedule": {
            "weekly": {"tuesday": [{"time": "16:00", "title": "логопед"}], "wednesday": []},
            "dates": {"2026-12-25": [{"title": "подарки", "notify_days": 5}]},
        },
        "countdown": {"window_days": 30, "events": [{"name": "Лето", "date": "06-01"}]},
    }
    now_day = at("14:00")
    d0 = active_config_digest(base, now_day)

    # Editing future weekday, inactive openai/piper, admin chips, render.*, or out-of-window date/countdown keeps digest unchanged
    future_only = {
        **base,
        "admin": {"models": {"gemini": ["gemini-3.5-flash-lite", "new-model"]}},
        "render": {"cache_days": 7},
        "llm": {**base["llm"], "openai": {"model": "other"}},
        "tts": {**base["tts"], "piper": {"length_scale": 1.4}},
        "schedule": {
            "weekly": {**base["schedule"]["weekly"], "wednesday": [{"time": "17:00", "title": "бассейн"}]},
            "dates": {"2026-12-25": [{"title": "подарки", "notify_days": 7}]},  # Dec 15 -> 10 days away > 7
        },
        "countdown": {"window_days": 30, "events": [{"name": "Лето", "date": "06-02"}]},
    }
    d_future = active_config_digest(future_only, now_day)
    assert d_future == d0

    m = RenderMeta(rendered_at=at("13:50").isoformat(), render_seconds=1.0,
                   config_mtime=100.0, config_version=1, config_digest=d0,
                   daypart="day", schedule_key="k")
    # Even if version/mtime bumped, identical active digest does not trigger re-render
    assert render_due(now_day, m, 200.0, CFG, daypart="day", schedule_key="k",
                      config_version=99, config_digest=d_future) is None

    # After 20:00 (night), target_date is Wednesday -> Wednesday change DOES change active digest
    now_night = at("20:10")
    assert active_config_digest(future_only, now_night) != active_config_digest(base, now_night)

    # Enabling notify_days wide enough for today changes digest immediately
    now_active_notice = {
        **base,
        "schedule": {**base["schedule"], "dates": {"2026-12-25": [{"title": "подарки", "notify_days": 12}]}},
    }
    d_notice = active_config_digest(now_active_notice, now_day)
    assert d_notice != d0
    assert render_due(now_day, m, 200.0, CFG, daypart="day", schedule_key="k",
                      config_version=2, config_digest=d_notice) == "config"

    # Per-event countdown window_days bringing an event into today's window changes digest
    cd_active = {
        **base,
        "countdown": {"window_days": 30, "events": [{"name": "Лето", "date": "06-01", "window_days": 200}]},
    }
    assert active_config_digest(cd_active, now_day) != d0

    # Distant future holiday in schedule.holidays does NOT trigger a re-render, whereas in-window countdown_days DOES
    far_hol = {
        **base,
        "schedule": {**base["schedule"], "holidays": [{"id": "catholic:boze_cialo", "enabled": True, "day_off": True, "countdown_days": 5}]},
    }
    assert active_config_digest(far_hol, now_day) == d0
    near_hol = {
        **base,
        "schedule": {**base["schedule"], "holidays": [{"id": "catholic:wigilia", "enabled": True, "day_off": True, "countdown_days": 12}]},
    }
    assert active_config_digest(near_hol, now_day) != d0
