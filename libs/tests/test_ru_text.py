import datetime as dt

import pytest

from yoto_common.ru_text import (
    cardinal,
    count,
    date_words,
    hour_gen_words,
    hour_range_words,
    ordinal_neuter,
    plural,
    temperature_words,
    time_words,
)


@pytest.mark.parametrize("n,expected", [
    (0, "ноль"), (1, "один"), (2, "два"), (11, "одиннадцать"), (21, "двадцать один"),
    (40, "сорок"), (99, "девяносто девять"), (100, "сто"), (365, "триста шестьдесят пять"),
    (-5, "минус пять"),
])
def test_cardinal(n, expected):
    assert cardinal(n) == expected


def test_cardinal_feminine():
    assert cardinal(2, "f") == "две"
    assert cardinal(21, "f") == "двадцать одна"


@pytest.mark.parametrize("n,form", [
    (1, "день"), (2, "дня"), (4, "дня"), (5, "дней"), (11, "дней"), (12, "дней"),
    (14, "дней"), (21, "день"), (22, "дня"), (25, "дней"), (111, "дней"), (101, "день"),
])
def test_plural(n, form):
    assert plural(n, "день", "дня", "дней") == form


def test_count():
    assert count(21, "день", "дня", "дней") == "двадцать один день"
    assert count(2, "минута", "минуты", "минут", "f") == "две минуты"


@pytest.mark.parametrize("n,expected", [
    (1, "первое"), (3, "третье"), (11, "одиннадцатое"), (20, "двадцатое"),
    (23, "двадцать третье"), (30, "тридцатое"), (31, "тридцать первое"),
])
def test_ordinal_neuter(n, expected):
    assert ordinal_neuter(n) == expected


def test_date_words():
    assert date_words(dt.date(2026, 12, 11)) == "одиннадцатое декабря"
    assert date_words(dt.date(2027, 3, 8)) == "восьмое марта"


@pytest.mark.parametrize("t,expected", [
    (0.2, "ноль градусов"), (2.6, "плюс три градуса"), (-1, "минус один градус"),
    (-5.4, "минус пять градусов"), (21, "плюс двадцать один градус"),
])
def test_temperature(t, expected):
    assert temperature_words(t) == expected


@pytest.mark.parametrize("hhmm,expected", [
    ("08:00", "в восемь часов утра"),
    ("08:30", "в восемь тридцать"),
    ("09:05", "в девять ноль пять"),
    ("12:00", "в полдень"),
    ("13:00", "в час дня"),
    ("16:00", "в четыре часа дня"),
    ("17:00", "в пять часов вечера"),
])
def test_time_words(hhmm, expected):
    assert time_words(hhmm) == expected


def test_hour_gen_and_ranges():
    assert hour_gen_words(12) == "полудня"
    assert hour_gen_words(13) == "часа дня"
    assert hour_gen_words(16) == "четырёх часов дня"
    assert hour_range_words(16, 16) == "около четырёх часов дня"
    assert hour_range_words(14, 16) == "примерно с двух до четырёх часов дня"
    assert hour_range_words(11, 14) == "примерно с одиннадцати часов утра до двух часов дня"
    assert hour_range_words(13, 15) == "примерно с часа до трёх часов дня"
