"""Russian number/date/time helpers.

TTS engines often read digits with wrong grammatical case ("11 декабря" ->
"одиннадцать декабря"), so we spell everything out ourselves.
"""

from __future__ import annotations

import datetime as dt

_UNITS_M = ["ноль", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять"]
_UNITS_F = ["ноль", "одна", "две", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять"]
_TEENS = [
    "десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать",
    "пятнадцать", "шестнадцать", "семнадцать", "восемнадцать", "девятнадцать",
]
_TENS = ["", "", "двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят", "семьдесят", "восемьдесят", "девяносто"]
_HUNDREDS = ["", "сто", "двести", "триста", "четыреста", "пятьсот", "шестьсот", "семьсот", "восемьсот", "девятьсот"]

WEEKDAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
WEEKDAY_KEYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS_GEN = [
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
]

_ORD_NEUTER = {
    1: "первое", 2: "второе", 3: "третье", 4: "четвёртое", 5: "пятое", 6: "шестое",
    7: "седьмое", 8: "восьмое", 9: "девятое", 10: "десятое", 11: "одиннадцатое",
    12: "двенадцатое", 13: "тринадцатое", 14: "четырнадцатое", 15: "пятнадцатое",
    16: "шестнадцатое", 17: "семнадцатое", 18: "восемнадцатое", 19: "девятнадцатое",
    20: "двадцатое", 30: "тридцатое",
}


def cardinal(n: int, gender: str = "m") -> str:
    """Spell out an integer in Russian (|n| < 1000)."""
    if n < 0:
        return "минус " + cardinal(-n, gender)
    if n == 0:
        return "ноль"
    if n >= 1000:
        return str(n)  # not needed for this app; let TTS cope
    units = _UNITS_F if gender == "f" else _UNITS_M
    parts: list[str] = []
    h, rest = divmod(n, 100)
    if h:
        parts.append(_HUNDREDS[h])
    if 10 <= rest <= 19:
        parts.append(_TEENS[rest - 10])
    else:
        t, u = divmod(rest, 10)
        if t:
            parts.append(_TENS[t])
        if u:
            parts.append(units[u])
    return " ".join(parts)


def plural(n: int, one: str, few: str, many: str) -> str:
    """Pick the right noun form: 1 день, 2 дня, 5 дней."""
    n = abs(n) % 100
    if 11 <= n <= 14:
        return many
    n %= 10
    if n == 1:
        return one
    if 2 <= n <= 4:
        return few
    return many


def count(n: int, one: str, few: str, many: str, gender: str = "m") -> str:
    """'двадцать один день', 'две минуты'."""
    return f"{cardinal(n, gender)} {plural(n, one, few, many)}"


def ordinal_neuter(n: int) -> str:
    if n in _ORD_NEUTER:
        return _ORD_NEUTER[n]
    tens, units = divmod(n, 10)
    return f"{_TENS[tens]} {_ORD_NEUTER[units]}"


def date_words(d: dt.date) -> str:
    """'одиннадцатое декабря'."""
    return f"{ordinal_neuter(d.day)} {MONTHS_GEN[d.month - 1]}"


def temperature_words(t: float) -> str:
    """'плюс два градуса', 'минус пять градусов', 'ноль градусов'."""
    n = round(t)
    word = plural(n, "градус", "градуса", "градусов")
    if n == 0:
        return f"ноль {word}"
    sign = "плюс" if n > 0 else "минус"
    return f"{sign} {cardinal(abs(n))} {word}"


_GEN_HOURS = {
    2: "двух", 3: "трёх", 4: "четырёх", 5: "пяти", 6: "шести",
    7: "семи", 8: "восьми", 9: "девяти", 10: "десяти", 11: "одиннадцати", 12: "двенадцати",
}


def _day_part_gen(h: int) -> str:
    if 5 <= h <= 11:
        return "утра"
    if 12 <= h <= 16:
        return "дня"
    if 17 <= h <= 23:
        return "вечера"
    return "ночи"


def hour_gen_words(hour: int) -> str:
    """Genitive hour phrase: 12 -> 'полудня', 13 -> 'часа дня', 16 -> 'четырёх часов дня'."""
    h = hour % 24
    if h == 0:
        return "полуночи"
    if h == 12:
        return "полудня"
    part = _day_part_gen(h)
    h12 = h % 12 or 12
    if h12 == 1:
        return f"часа {part}"
    return f"{_GEN_HOURS[h12]} часов {part}"


def hour_range_words(start_hour: int, end_hour: int) -> str:
    """Natural Russian range: 'около четырёх часов дня' or 'примерно с двух до пяти часов дня'."""
    h1, h2 = start_hour % 24, end_hour % 24
    if h1 == h2:
        return f"около {hour_gen_words(h1)}"
    p1, p2 = _day_part_gen(h1), _day_part_gen(h2)
    h1_12 = h1 % 12 or 12
    if p1 == p2 and h1 != 12 and h2 != 12:
        start_tok = "часа" if h1_12 == 1 else _GEN_HOURS[h1_12]
        return f"примерно с {start_tok} до {hour_gen_words(h2)}"
    return f"примерно с {hour_gen_words(h1)} до {hour_gen_words(h2)}"


def time_words(hhmm: str) -> str:
    """Child-friendly time: '16:00' -> 'в четыре часа дня', '16:30' -> 'в четыре тридцать'."""
    h, m = (int(x) for x in hhmm.split(":"))
    part = _day_part_gen(h)
    h12 = h % 12 or 12
    if m == 0:
        if h == 12:
            return "в полдень"
        if h12 == 1:
            return f"в час {part}"
        return f"в {count(h12, 'час', 'часа', 'часов')} {part}"
    minutes = cardinal(m, "f") if m >= 10 else f"ноль {cardinal(m, 'f')}"
    return f"в {cardinal(h12)} {minutes}"
