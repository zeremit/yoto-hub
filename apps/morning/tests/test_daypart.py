import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from morning.daypart import DaypartCfg, daypart_of, next_boundary_after, target_date_of

TZ = ZoneInfo("Europe/Warsaw")


def at(day: dt.date, hhmm: str) -> dt.datetime:
    h, m = map(int, hhmm.split(":"))
    return dt.datetime.combine(day, dt.time(h, m), tzinfo=TZ)


D = dt.date(2026, 12, 14)


@pytest.mark.parametrize("hhmm,expected", [
    ("04:59", "night"),
    ("05:00", "morning"),
    ("11:59", "morning"),
    ("12:00", "day"),
    ("16:59", "day"),
    ("17:00", "evening"),
    ("19:59", "evening"),
    ("20:00", "night"),
    ("23:59", "night"),
    ("00:00", "night"),
])
def test_daypart_boundaries(hhmm, expected):
    assert daypart_of(at(D, hhmm)) == expected


def test_target_date_for_night_before_and_after_midnight():
    assert target_date_of(at(D, "19:59")) == D
    assert target_date_of(at(D, "20:00")) == D + dt.timedelta(days=1)
    assert target_date_of(at(D + dt.timedelta(days=1), "01:30")) == D + dt.timedelta(days=1)


def test_next_boundary_after():
    assert next_boundary_after(at(D, "03:00")) == at(D, "05:00")
    assert next_boundary_after(at(D, "05:00")) == at(D, "12:00")
    assert next_boundary_after(at(D, "16:59")) == at(D, "17:00")
    assert next_boundary_after(at(D, "21:00")) == at(D + dt.timedelta(days=1), "05:00")


def test_custom_dayparts_config():
    cfg = DaypartCfg.from_config({"dayparts": {"night": "20:30"}})
    assert daypart_of(at(D, "20:15"), cfg) == "evening"
    assert daypart_of(at(D, "20:30"), cfg) == "night"
