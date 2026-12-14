from __future__ import annotations

import datetime as dt

import pytest

from yoto_common import holidays as H


def test_gregorian_easter_known_years():
    assert H.gregorian_easter(2024) == dt.date(2024, 3, 31)
    assert H.gregorian_easter(2025) == dt.date(2025, 4, 20)
    assert H.gregorian_easter(2026) == dt.date(2026, 4, 5)
    assert H.gregorian_easter(2027) == dt.date(2027, 3, 28)
    assert H.gregorian_easter(2028) == dt.date(2028, 4, 16)


def test_julian_easter_known_years():
    # In 2025 both Catholic and Orthodox Easter fall on April 20.
    assert H.julian_easter(2025) == dt.date(2025, 4, 20)
    assert H.julian_easter(2026) == dt.date(2026, 4, 12)
    assert H.julian_easter(2027) == dt.date(2027, 5, 2)


def test_movable_catholic_and_polish_holidays():
    # 2026: Easter Apr 5 -> Tlusty Czwartek Feb 12, Lany Poniedzialek Apr 6, Boze Cialo Jun 4
    assert H.resolve_date_for_year("catholic:tlusty_czwartek", 2026) == dt.date(2026, 2, 12)
    assert H.resolve_date_for_year("catholic:lany_poniedzialek", 2026) == dt.date(2026, 4, 6)
    assert H.resolve_date_for_year("catholic:boze_cialo", 2026) == dt.date(2026, 6, 4)
    assert H.resolve_date_for_year("polish:trzech_kroli", 2026) == dt.date(2026, 1, 6)
    assert H.resolve_date_for_year("polish:niepodleglosci", 2026) == dt.date(2026, 11, 11)
    assert H.resolve_date_for_year("orthodox:christmas", 2026) == dt.date(2026, 1, 7)


def test_date_expressions_and_next_occurrence():
    assert H.resolve_date_for_year("easter+60", 2027) == dt.date(2027, 5, 27)
    assert H.resolve_date_for_year("orthodox_easter-7", 2026) == dt.date(2026, 4, 5)
    # After 2026-04-05 Easter passes, next_date_spec rolls forward to 2027-03-28.
    assert H.next_date_spec("catholic:easter", dt.date(2026, 4, 6)) == dt.date(2027, 3, 28)
    assert H.next_date_spec("polish:trzech_kroli", dt.date(2026, 12, 14)) == dt.date(2027, 1, 6)
    # Leap-day MM-DD rolls forward to next leap year.
    assert H.next_date_spec("02-29", dt.date(2025, 1, 1)) == dt.date(2028, 2, 29)


def test_nth_weekday():
    # US Thanksgiving / 4th Thursday of Nov 2026 = Nov 26; last Monday of May 2026 = May 25
    assert H.nth_weekday(2026, 11, 3, 4) == dt.date(2026, 11, 26)
    assert H.nth_weekday(2026, 5, 0, -1) == dt.date(2026, 5, 25)


class _SampleTradition(H.TraditionProvider):
    tradition = "custom_demo"
    label_ru = "Демо-традиция"
    label_en = "Demo tradition"

    def holidays(self):
        return [
            H.HolidayDef(
                id="custom_demo:thanksgiving",
                tradition=self.tradition,
                tradition_label_ru=self.label_ru,
                tradition_label_en=self.label_en,
                name="День благодарения",
                name_gen="Дня благодарения",
                label_ru="День благодарения",
                label_en="Thanksgiving",
                default_day_off=True,
                rule="nov-4th-thu",
                resolver=lambda y: H.nth_weekday(y, 11, 3, 4),
            )
        ]


def test_custom_provider_via_config_and_validation():
    cfg = {"holidays": {"providers": [f"{__name__}:_SampleTradition"]}}
    assert H.is_valid_date_spec("custom_demo:thanksgiving", cfg)
    assert H.resolve_date_for_year("custom_demo:thanksgiving", 2026, cfg) == dt.date(2026, 11, 26)
    assert not H.is_valid_date_spec("custom_demo:missing", cfg)
    assert not H.is_valid_date_spec("02-30")
    assert H.is_valid_date_spec("easter+60")
    assert H.is_valid_date_spec("polish:trzech_kroli")


def test_serialize_catalog_includes_all_three_traditions():
    rows = H.serialize_catalog(dt.date(2026, 12, 14))
    traditions = {r["tradition"] for r in rows}
    ids = {r["id"] for r in rows}
    assert traditions == {"catholic", "orthodox", "polish"}
    assert {"polish:nowy_rok", "polish:trzech_kroli", "polish:sylwester", "catholic:boze_narodzenie", "catholic:boze_cialo", "orthodox:easter"} <= ids
    assert "polish:boze_narodzenie" not in ids
    tk = next(r for r in rows if r["id"] == "polish:trzech_kroli")
    assert tk["next_date"] == "2027-01-06"
    assert tk["default_day_off"] is True
    syl = next(r for r in rows if r["id"] == "polish:sylwester")
    assert syl["next_date"] == "2026-12-31"
    assert syl["default_day_off"] is False


def test_slash_dd_mm_yyyy_and_dd_mm_date_specs():
    assert H.resolve_date_for_year("24/12/2026", 2026) == dt.date(2026, 12, 24)
    assert H.resolve_date_for_year("24/12/2026", 2027) is None
    assert H.resolve_date_for_year("06/01", 2027) == dt.date(2027, 1, 6)
    assert H.next_date_spec("15/03", dt.date(2026, 12, 14)) == dt.date(2027, 3, 15)
    assert H.is_valid_date_spec("25/12/2026")
    assert H.is_valid_date_spec("29/02")
    assert not H.is_valid_date_spec("31/02")
    assert not H.is_valid_date_spec("29/02/2026")
