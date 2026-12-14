"""Pluggable movable & fixed holiday calendar catalog (pure stdlib).

Built-in traditions: ``catholic``, ``orthodox``, and ``polish``.
Custom religions or family calendars can be registered at runtime via
:func:`register_tradition` or configured under ``holidays.providers`` as
``"module:ClassName"`` entries (the same plugin pattern as TTS/LLM).
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Sequence

from yoto_common import import_object

_OFFSET_RE = re.compile(r"^(easter|orthodox_easter)([+-]\d+)?$")
_FULL_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SLASH_FULL_DATE_RE = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")
_MONTH_DAY_RE = re.compile(r"^\d{2}-\d{2}$")
_SLASH_DAY_MONTH_RE = re.compile(r"^(\d{2})/(\d{2})$")
_HOLIDAY_ID_RE = re.compile(r"^[a-z0-9_]+:[a-z0-9_]+$")


def gregorian_easter(year: int) -> dt.date:
    """Compute Gregorian (Catholic/Protestant) Easter Sunday using Meeus/Jones/Butcher."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return dt.date(year, month, day)


def julian_easter(year: int) -> dt.date:
    """Compute Orthodox Easter Sunday in the Gregorian calendar (Gauss + shift)."""
    a = year % 4
    b = year % 7
    c = year % 19
    d = (19 * c + 15) % 30
    e = (2 * a + 4 * b - d + 34) % 7
    month = (d + e + 114) // 31
    day = ((d + e + 114) % 31) + 1
    julian_date = dt.date(year, month, day)
    # Julian-to-Gregorian delta for any year >= 1583 (13 days in 1900..2099).
    shift = (year // 100) - (year // 400) - 2
    return julian_date + dt.timedelta(days=shift)


def nth_weekday(year: int, month: int, weekday: int, n: int) -> dt.date:
    """Return the n-th weekday (0=Mon..6=Sun; n>0 or n=-1 for last) in a month."""
    if n == 0:
        raise ValueError("n must be non-zero")
    if n > 0:
        first = dt.date(year, month, 1)
        delta = (weekday - first.weekday()) % 7
        day = 1 + delta + (n - 1) * 7
        res = dt.date(year, month, day)
        if res.month != month:
            raise ValueError(f"Month {year}-{month:02d} does not have a {n}-th weekday {weekday}")
        return res
    next_month = dt.date(year + (month // 12), (month % 12) + 1, 1)
    last = next_month - dt.timedelta(days=1)
    back = (last.weekday() - weekday) % 7
    res = last - dt.timedelta(days=back + (-n - 1) * 7)
    if res.month != month:
        raise ValueError(f"Month {year}-{month:02d} does not have a {n}-th weekday {weekday}")
    return res


def _fixed(month: int, day: int) -> Callable[[int], dt.date]:
    return lambda year: dt.date(year, month, day)


def _easter_offset(days: int, *, orthodox: bool = False) -> Callable[[int], dt.date]:
    base = julian_easter if orthodox else gregorian_easter
    return lambda year: base(year) + dt.timedelta(days=days)


@dataclass(frozen=True)
class HolidayDef:
    """Exported metadata and pure date resolver for a single holiday."""

    id: str
    tradition: str
    tradition_label_ru: str
    tradition_label_en: str
    name: str
    name_gen: str
    label_ru: str
    label_en: str
    default_day_off: bool
    rule: str
    resolver: Callable[[int], dt.date]
    default_title: str = ""

    def resolve(self, year: int) -> dt.date:
        return self.resolver(year)

    def next_date(self, today: dt.date) -> dt.date:
        d = self.resolve(today.year)
        if d < today:
            d = self.resolve(today.year + 1)
        return d

    def default_schedule_title(self) -> str:
        if self.default_title:
            return self.default_title
        if self.default_day_off:
            return f"{self.name}, садика нет"
        return self.name


class TraditionProvider:
    """Base class for a holiday tradition / religion catalog provider."""

    tradition: str = ""
    label_ru: str = ""
    label_en: str = ""

    def holidays(self) -> Sequence[HolidayDef]:
        raise NotImplementedError


class CatholicTradition(TraditionProvider):
    tradition = "catholic"
    label_ru = "Католические праздники"
    label_en = "Catholic feasts"

    def holidays(self) -> Sequence[HolidayDef]:
        t, ru, en = self.tradition, self.label_ru, self.label_en
        return [
            HolidayDef(
                id=f"{t}:tlusty_czwartek",
                tradition=t, tradition_label_ru=ru, tradition_label_en=en,
                name="Жирный четверг", name_gen="Жирного четверга",
                label_ru="Жирный четверг (Tłusty Czwartek)",
                label_en="Fat Thursday (Tłusty Czwartek)",
                default_day_off=False, rule="easter-52",
                resolver=_easter_offset(-52),
                default_title="Жирный четверг — день пончиков!",
            ),
            HolidayDef(
                id=f"{t}:easter",
                tradition=t, tradition_label_ru=ru, tradition_label_en=en,
                name="католическая Пасха", name_gen="католической Пасхи",
                label_ru="Католическая Пасха (Wielkanoc)",
                label_en="Catholic Easter (Wielkanoc)",
                default_day_off=True, rule="easter",
                resolver=_easter_offset(0),
            ),
            HolidayDef(
                id=f"{t}:lany_poniedzialek",
                tradition=t, tradition_label_ru=ru, tradition_label_en=en,
                name="Пасхальный понедельник", name_gen="Пасхального понедельника",
                label_ru="Пасхальный понедельник (Lany Poniedziałek)",
                label_en="Easter Monday (Lany Poniedziałek)",
                default_day_off=True, rule="easter+1",
                resolver=_easter_offset(1),
            ),
            HolidayDef(
                id=f"{t}:boze_cialo",
                tradition=t, tradition_label_ru=ru, tradition_label_en=en,
                name="праздник Божьего Тела", name_gen="праздника Божьего Тела",
                label_ru="Праздник Тела Христова (Boże Ciało)",
                label_en="Corpus Christi (Boże Ciało)",
                default_day_off=True, rule="easter+60",
                resolver=_easter_offset(60),
            ),
            HolidayDef(
                id=f"{t}:wigilia",
                tradition=t, tradition_label_ru=ru, tradition_label_en=en,
                name="Сочельник", name_gen="Сочельника",
                label_ru="Сочельник (Wigilia)",
                label_en="Christmas Eve (Wigilia)",
                default_day_off=True, rule="12-24",
                resolver=_fixed(12, 24),
            ),
            HolidayDef(
                id=f"{t}:boze_narodzenie",
                tradition=t, tradition_label_ru=ru, tradition_label_en=en,
                name="Рождество", name_gen="Рождества",
                label_ru="Католическое Рождество (Boże Narodzenie)",
                label_en="Catholic Christmas (Boże Narodzenie)",
                default_day_off=True, rule="12-25",
                resolver=_fixed(12, 25),
            ),
        ]


class OrthodoxTradition(TraditionProvider):
    tradition = "orthodox"
    label_ru = "Православные праздники"
    label_en = "Orthodox feasts"

    def holidays(self) -> Sequence[HolidayDef]:
        t, ru, en = self.tradition, self.label_ru, self.label_en
        return [
            HolidayDef(
                id=f"{t}:easter",
                tradition=t, tradition_label_ru=ru, tradition_label_en=en,
                name="православная Пасха", name_gen="православной Пасхи",
                label_ru="Православная Пасха",
                label_en="Orthodox Easter",
                default_day_off=False, rule="orthodox_easter",
                resolver=_easter_offset(0, orthodox=True),
            ),
            HolidayDef(
                id=f"{t}:christmas",
                tradition=t, tradition_label_ru=ru, tradition_label_en=en,
                name="православное Рождество", name_gen="православного Рождества",
                label_ru="Православное Рождество",
                label_en="Orthodox Christmas",
                default_day_off=False, rule="01-07",
                resolver=_fixed(1, 7),
            ),
        ]


class PolishTradition(TraditionProvider):
    tradition = "polish"
    label_ru = "Польские госвыходные"
    label_en = "Polish public holidays"

    def holidays(self) -> Sequence[HolidayDef]:
        t, ru, en = self.tradition, self.label_ru, self.label_en
        return [
            HolidayDef(
                id=f"{t}:nowy_rok",
                tradition=t, tradition_label_ru=ru, tradition_label_en=en,
                name="Новый год", name_gen="Нового года",
                label_ru="Новый год (Nowy Rok)",
                label_en="New Year's Day (Nowy Rok)",
                default_day_off=True, rule="01-01",
                resolver=_fixed(1, 1),
            ),
            HolidayDef(
                id=f"{t}:trzech_kroli",
                tradition=t, tradition_label_ru=ru, tradition_label_en=en,
                name="день Трёх Королей", name_gen="дня Трёх Королей",
                label_ru="Три короля / Богоявление (Trzech Króli)",
                label_en="Epiphany / Three Kings (Trzech Króli)",
                default_day_off=True, rule="01-06",
                resolver=_fixed(1, 6),
            ),
            HolidayDef(
                id=f"{t}:swieto_pracy",
                tradition=t, tradition_label_ru=ru, tradition_label_en=en,
                name="День труда", name_gen="Дня труда",
                label_ru="День труда (1 maja)",
                label_en="Labour Day (1 maja)",
                default_day_off=True, rule="05-01",
                resolver=_fixed(5, 1),
            ),
            HolidayDef(
                id=f"{t}:konstytucja_3_maja",
                tradition=t, tradition_label_ru=ru, tradition_label_en=en,
                name="День Конституции третьего мая", name_gen="Дня Конституции третьего мая",
                label_ru="День Конституции 3 мая",
                label_en="Constitution Day (3 maja)",
                default_day_off=True, rule="05-03",
                resolver=_fixed(5, 3),
            ),
            HolidayDef(
                id=f"{t}:wniebowziecie",
                tradition=t, tradition_label_ru=ru, tradition_label_en=en,
                name="праздник Пятнадцатого августа", name_gen="праздника Войска Польского",
                label_ru="Успение / День Войска Польского (15 sierpnia)",
                label_en="Assumption / Armed Forces Day (15 sierpnia)",
                default_day_off=True, rule="08-15",
                resolver=_fixed(8, 15),
            ),
            HolidayDef(
                id=f"{t}:wszystkich_swietych",
                tradition=t, tradition_label_ru=ru, tradition_label_en=en,
                name="День всех святых", name_gen="Дня всех святых",
                label_ru="День всех святых (Wszystkich Świętych)",
                label_en="All Saints' Day (Wszystkich Świętych)",
                default_day_off=True, rule="11-01",
                resolver=_fixed(11, 1),
            ),
            HolidayDef(
                id=f"{t}:niepodleglosci",
                tradition=t, tradition_label_ru=ru, tradition_label_en=en,
                name="День независимости Польши", name_gen="Дня независимости Польши",
                label_ru="День независимости Польши (11 listopada)",
                label_en="Polish Independence Day (11 listopada)",
                default_day_off=True, rule="11-11",
                resolver=_fixed(11, 11),
            ),
            HolidayDef(
                id=f"{t}:sylwester",
                tradition=t, tradition_label_ru=ru, tradition_label_en=en,
                name="Сильвестр", name_gen="Сильвестра",
                label_ru="Канун Нового года / Сильвестр (Sylwester)",
                label_en="New Year's Eve (Sylwester)",
                default_day_off=False, rule="12-31",
                resolver=_fixed(12, 31),
                default_title="канун Нового года, Сильвестр",
            ),
        ]


_REGISTERED_PROVIDERS: list[TraditionProvider] = [
    CatholicTradition(),
    OrthodoxTradition(),
    PolishTradition(),
]


def register_tradition(provider: TraditionProvider) -> None:
    """Register a tradition provider globally (replacing any existing one with the same key)."""
    global _REGISTERED_PROVIDERS
    _REGISTERED_PROVIDERS = [
        p for p in _REGISTERED_PROVIDERS if p.tradition != provider.tradition
    ] + [provider]


def _extract_provider_specs(config_or_providers: Any) -> list[str]:
    if config_or_providers is None:
        return []
    if isinstance(config_or_providers, dict):
        raw = (config_or_providers.get("holidays") or {}).get("providers") or []
        return [str(x).strip() for x in raw if str(x).strip()]
    return [str(x).strip() for x in config_or_providers if str(x).strip()]


def _instantiate_provider(spec: str) -> TraditionProvider:
    obj = import_object(spec)
    if isinstance(obj, type):
        obj = obj()
    if not hasattr(obj, "holidays"):
        raise TypeError(f"Holiday provider {spec!r} must define .holidays()")
    return obj


def holiday_catalog(config_or_providers: Any = None) -> dict[str, HolidayDef]:
    """Return {holiday_id: HolidayDef} across built-in and configured providers."""
    out: dict[str, HolidayDef] = {}
    providers: list[TraditionProvider] = list(_REGISTERED_PROVIDERS)
    for spec in _extract_provider_specs(config_or_providers):
        providers.append(_instantiate_provider(spec))
    for prov in providers:
        for h in prov.holidays():
            out[h.id] = h
    return out


def list_holidays(config_or_providers: Any = None) -> list[HolidayDef]:
    """Return all exported holiday definitions in registration order."""
    return list(holiday_catalog(config_or_providers).values())


def serialize_catalog(today: dt.date, config_or_providers: Any = None) -> list[dict[str, Any]]:
    """Serialize exported holidays with next computed date for API/admin UI."""
    items: list[dict[str, Any]] = []
    for h in list_holidays(config_or_providers):
        items.append({
            "id": h.id,
            "tradition": h.tradition,
            "tradition_label_ru": h.tradition_label_ru,
            "tradition_label_en": h.tradition_label_en,
            "name": h.name,
            "name_gen": h.name_gen,
            "label_ru": h.label_ru,
            "label_en": h.label_en,
            "default_day_off": h.default_day_off,
            "default_title": h.default_schedule_title(),
            "rule": h.rule,
            "next_date": h.next_date(today).isoformat(),
        })
    return items


def get_holiday(holiday_id: str, config_or_providers: Any = None) -> HolidayDef | None:
    return holiday_catalog(config_or_providers).get(str(holiday_id).strip())


def parse_explicit_date(raw: str) -> dt.date | None:
    """Parse an explicit date formatted as YYYY-MM-DD or dd/MM/yyyy."""
    s = str(raw or "").strip()
    if _FULL_DATE_RE.match(s):
        return dt.date.fromisoformat(s)
    m = _SLASH_FULL_DATE_RE.match(s)
    if m:
        day, month, year = map(int, m.groups())
        return dt.date(year, month, day)
    return None


def _parse_month_day(s: str) -> tuple[int, int] | None:
    if _MONTH_DAY_RE.match(s):
        month, day = map(int, s.split("-"))
        dt.date(2024, month, day)
        return month, day
    m = _SLASH_DAY_MONTH_RE.match(s)
    if m:
        day, month = map(int, m.groups())
        dt.date(2024, month, day)
        return month, day
    return None


def resolve_date_for_year(
    spec: str, year: int, config_or_providers: Any = None
) -> dt.date | None:
    """Resolve ``spec`` within ``year``, returning ``None`` if a fixed date belongs to another year."""
    s = str(spec).strip()
    explicit = parse_explicit_date(s)
    if explicit is not None:
        return explicit if explicit.year == year else None
    md = _parse_month_day(s)
    if md is not None:
        try:
            return dt.date(year, md[0], md[1])
        except ValueError:
            return None
    m = _OFFSET_RE.match(s)
    if m:
        kind, off_str = m.groups()
        base = julian_easter(year) if kind == "orthodox_easter" else gregorian_easter(year)
        return base + dt.timedelta(days=int(off_str or 0))
    h = get_holiday(s, config_or_providers)
    if h is not None:
        return h.resolve(year)
    raise ValueError(f"Unknown date or holiday spec: {spec!r}")


def next_date_spec(
    spec: str, today: dt.date, config_or_providers: Any = None
) -> dt.date | None:
    """Return the next upcoming date (>= today, or past if one-off explicit date) for ``spec``."""
    s = str(spec).strip()
    explicit = parse_explicit_date(s)
    if explicit is not None:
        return explicit
    for y in range(today.year, today.year + 9):
        d = resolve_date_for_year(s, y, config_or_providers)
        if d is not None and d >= today:
            return d
    return None


def is_valid_date_spec(spec: str, config_or_providers: Any = None) -> bool:
    """Validate YYYY-MM-DD, dd/MM/yyyy, MM-DD, dd/MM, easter[±N], or known <tradition>:<slug>."""
    s = str(spec or "").strip()
    if not s:
        return False
    try:
        if parse_explicit_date(s) is not None:
            return True
        if _parse_month_day(s) is not None:
            return True
    except ValueError:
        return False
    if _OFFSET_RE.match(s):
        return True
    if _HOLIDAY_ID_RE.match(s):
        return get_holiday(s, config_or_providers) is not None
    return False


def iter_export_ids(traditions: Iterable[str] | None = None, config_or_providers: Any = None) -> list[str]:
    """Convenience helper listing exported holiday IDs (optionally filtered by tradition)."""
    wanted = set(traditions) if traditions is not None else None
    return [
        h.id for h in list_holidays(config_or_providers)
        if wanted is None or h.tradition in wanted
    ]
