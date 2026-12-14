# 0007. Pluggable Holiday Catalog and Movable Dates

- **Status:** accepted
- **Date:** 2026-12-14

## Context
Family life in Poland spans movable Catholic feasts (Wielkanoc, Lany Poniedziałek, Boże Ciało, Tłusty Czwartek), Orthodox feasts (Православная Пасха, Рождество), and Polish statutory public holidays (Trzech Króli on 6 January, 1/3 May, 15 August, 1 and 11 November, Christmas). Hardcoding per-year `YYYY-MM-DD` dates in `schedule.dates` and `countdown.events` forces parents to maintain dates every year and cannot express "day off kindergarten" or multi-tradition holidays cleanly. Meanwhile, other hub apps or additional family traditions (e.g. Hebrew, Islamic, school terms) should be easy to plug in without altering `digest` internals.

## Decision
1. **Shared pure-Python module (`libs/yoto_common/holidays.py`):**
   - Uses stdlib only (Gregorian Easter via Meeus/Jones/Butcher, Julian Easter via Gauss + Julian-to-Gregorian calendar offset, and `nth_weekday`), keeping `yoto_common` free of external calendar dependencies or network calls.
   - Defines `HolidayDef(id, tradition, tradition_label_ru, tradition_label_en, name, name_gen, default_day_off, rule, resolver)` and a `TraditionProvider` protocol / registry (`register_tradition`, plus dynamic plugin loading from `holidays.providers: ["mod:Class"]`).
   - Ships three built-in traditions (`catholic`, `orthodox`, `polish`) exporting canonical `<tradition>:<slug>` IDs including `catholic:tlusty_czwartek`, `catholic:easter`, `catholic:lany_poniedzialek`, `catholic:boze_cialo`, `catholic:wigilia`, `catholic:boze_narodzenie`, `orthodox:easter`, `orthodox:christmas`, and `polish:nowy_rok` (`01-01`), `polish:trzech_kroli` (`01-06`), `polish:swieto_pracy`, `polish:konstytucja_3_maja`, `polish:wniebowziecie`, `polish:wszystkich_swietych`, `polish:niepodleglosci`, `polish:sylwester` (`12-31`).
   - Exposes `resolve_date_spec(spec, year_or_date, ...)` and `next_date_spec(spec, today, ...)` supporting `YYYY-MM-DD`, `dd/MM/yyyy`, `MM-DD`, `dd/MM`, `<tradition>:<slug>`, and `easter[±N]` / `orthodox_easter[±N]`.
2. **Schedule & Countdown Integration (`digest/blocks/` & `digest/scheduler.py`):**
   - `schedule.holidays` stores enabled holiday selections (`id`, `enabled`, `day_off`, optional `title`, optional `note`, and optional `countdown_days`). When a holiday lands on `target_date` with `day_off: true`, it replaces the regular weekly schedule (`has_kindergarten == False`). When `countdown_days > 0`, the holiday also feeds directly into `countdown` during `1..countdown_days` days before the date (using `HolidayDef.name`/`name_gen`, deduplicated against manual `countdown.events`), avoiding duplicate announcements between `schedule` and `countdown`. (Legacy `notify_days` in YAML remains supported in `upcoming_notices` for backward compatibility.)
   - `countdown.events[].date` accepts `<tradition>:<slug>` and `easter[±N]` specs in addition to `MM-DD`/`dd/MM` and `YYYY-MM-DD`/`dd/MM/yyyy`.
   - `active_config_digest` hashes only enabled holidays currently landing on `target_date` or inside their `countdown_days`/`notify_days` window, preventing unprompted re-renders when toggling distant future holidays.
3. **Exported Catalog in Admin UI (`digest/admin.py` & `digest/admin.html`):**
   - `/admin/api/state` returns the live exported `holiday_catalog` (grouped by tradition with next resolved date).
   - The `Schedule & countdowns` tab displays a dedicated **Holidays** checklist section where parents toggle holidays, `day_off`, custom `title`, `note`, and `countdown_days` without typing dates manually or duplicating holidays into `countdown`.

## Consequences
- Parents manage Polish/Catholic/Orthodox/custom holidays once via checkboxes; movable dates roll forward automatically every year.
- Adding a new religion or tradition requires only registering a `TraditionProvider` without changing UI forms or scheduling logic.
- Invalid `<tradition>:<slug>` references are caught with HTTP `422` at save time in `/admin/api/config`.
