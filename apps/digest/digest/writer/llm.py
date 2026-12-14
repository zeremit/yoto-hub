"""LLM-powered digest writer: separate caches for main script and weather.

* `main` (greeting, schedule, countdown, Polish word, riddle, goodbye) is
  cached by `(date, daypart, style, model, main_facts)` -> ~4–5 calls/day.
* `weather` is rewritten in a separate short call cached by
  `(target_date, daypart, model, weather_facts)` -> 0 calls if weather didn't
  change, and no full-episode rewrite when it does.

Both parts fall back independently to local template segments on any error.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Optional

from digest.core import Context, Segment
from digest.writer import TextWriter
from yoto_common.llm import create_llm
from yoto_common.metrics import LLM_DURATION, LLM_REQUESTS

log = logging.getLogger(__name__)

WEATHER_MARKER = "{{WEATHER}}"

DAYPART_LABELS = {
    "morning": "утро (ребёнок проснулся, собирается на день)",
    "day": "день (часть дел могла пройти, впереди остаток дня)",
    "evening": "вечер (день заканчивается, остались вечерние дела или отдых)",
    "night": "перед сном (спокойный тон ко сну, рассказываем про план и погоду на завтра, желаем спокойной ночи)",
}

DEFAULT_STYLES = [
    "тёплый и весёлый ведущий детского аудиошоу",
    "добрый сказочник, который описывает обычный день как маленькое приключение",
    "капитан уютного звездолёта, ведущий бортовой журнал дня",
    "любознательный исследователь природы и следопыт",
    "весёлый старший друг, который поддерживает и подбадривает",
]

MAIN_SYSTEM_PROMPT = """\
Ты пишешь короткий аудиовыпуск для мальчика ({name}, {age} лет).
Семья говорит по-русски и живёт в Польше ({city}), поэтому в выпуске есть польские фразы.
Сейчас время суток: {daypart_desc}.

Правила:
1. Сохрани ВСЕ факты из черновика без искажений: дату/день, оставшиеся дела (или план на завтра), \
обратный отсчёт, польское слово дня с переводом и примером, загадку и ответ на неё. \
Не придумывай новых дел или фактов!
2. Обязательно перепиши русские фразы черновика СВОИМИ СЛОВАМИ в заданном стиле — \
не копируй предложения дословно, добавь живые связки и тёплое обращение ({name}, не меняй имя на «Тим»/«Тимка»). \
Тон — соразмерно времени суток (бодро утром/днём, спокойно и уютно перед сном), короткие фразы для ребёнка {age} лет.
3. Все русские числа, даты и время пиши ТОЛЬКО словами (как в черновике), без цифр.
4. Все польские слова, имя по-польски и польские примеры ОБЯЗАТЕЛЬНО выноси в отдельные \
сегменты с `"lang": "pl"` и не меняй их польское написание.
5. Если в черновике есть загадка с паузой, поставь `"pause": 4.0` после вопроса (или «Подумай…») перед ответом.
6. Если в черновике есть строка `{marker}`, обязательно сохрани её отдельным сегментом \
`{{"lang": "ru", "text": "{marker}", "pause": 0.4}}` на том же месте — туда подставится погода.
7. Верни ТОЛЬКО валидный JSON вида:
{{"segments": [{{"lang": "ru", "text": "...", "pause": 0.5}}, {{"lang": "pl", "text": "...", "pause": 0.6}}]}}
"""

WEATHER_SYSTEM_PROMPT = """\
Ты озвучиваешь короткую сводку погоды внутри аудиовыпуска для мальчика ({name}, {age} лет) в {city}.
Время суток (для тона, не обязательно проговаривать вслух): {daypart_desc}.
Перепиши исходные фразы СВОИМИ СЛОВАМИ живо и тепло, сохранив ВСЕ точные температуры (словами, без цифр!), \
точное время ожидаемых осадков и явлений (к какому часу или до какого часа) и советы по одежде. \
Не здоровайся и не прощайся (приветствие и пожелание добрых снов/дня уже есть в начале и в конце выпуска), \
и не искажай имя (только {name}). Длина — 2–4 коротких предложения.
Верни ТОЛЬКО JSON: {{"segments": [{{"lang": "ru", "text": "...", "pause": 0.4}}]}}
"""

_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


def _format_facts(segments: list[Segment]) -> str:
    lines = []
    for s in segments:
        if not s.text.strip():
            continue
        pause_note = f" (pause={s.pause}s)" if s.pause >= 2.0 else ""
        lines.append(f"[{s.lang}]{pause_note} {s.text}")
    return "\n".join(lines)


def _error_record(err: Exception, tz: Any) -> dict[str, str]:
    return {
        "at": dt.datetime.now(tz).isoformat(timespec="seconds"),
        "message": f"{type(err).__name__}: {err}",
    }


def _parse_segments(raw: str, expect_pl: bool, min_chars: int, max_chars: int,
                    min_segments: int = 3) -> list[Segment]:
    cleaned = _FENCE_RE.sub("", raw.strip())
    data = json.loads(cleaned)
    items = data.get("segments") if isinstance(data, dict) else data
    if not isinstance(items, list) or len(items) < min_segments:
        raise ValueError(f"LLM output must contain at least {min_segments} segments")

    out: list[Segment] = []
    total_chars = 0
    has_pl = False
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Segment must be an object")
        lang = str(item.get("lang", "ru")).strip().lower()
        text = str(item.get("text", "")).strip()
        if lang not in ("ru", "pl"):
            raise ValueError(f"Unsupported segment lang: {lang!r}")
        if not text:
            continue
        pause = max(0.0, min(float(item.get("pause", 0.5)), 8.0))
        out.append(Segment(text=text, lang=lang, pause=pause))
        total_chars += len(text.replace(WEATHER_MARKER, ""))
        if lang == "pl":
            has_pl = True

    if not (min_chars <= total_chars <= max_chars):
        raise ValueError(f"Episode length out of bounds: {total_chars} chars")
    if expect_pl and not has_pl:
        raise ValueError("LLM output dropped Polish segments")
    return out


def _split_weather_slot(segments: list[Segment]) -> tuple[list[Segment], list[Segment]]:
    """Replace contiguous weather segments with a single WEATHER_MARKER placeholder."""
    weather: list[Segment] = []
    main: list[Segment] = []
    inserted = False
    for s in segments:
        if s.block == "weather":
            weather.append(s)
            if not inserted:
                main.append(Segment(WEATHER_MARKER, lang="ru", pause=0.4, block="weather_slot"))
                inserted = True
        else:
            main.append(s)
    return main, weather


def _merge_weather(main: list[Segment], weather: list[Segment]) -> list[Segment]:
    if not weather:
        return [s for s in main if WEATHER_MARKER not in s.text]
    out: list[Segment] = []
    placed = False
    for s in main:
        if WEATHER_MARKER not in s.text:
            out.append(s)
            continue
        before, _, after = s.text.partition(WEATHER_MARKER)
        if before.strip(" ,.!?:;-"):
            out.append(Segment(before.strip(), lang=s.lang, pause=0.4))
        if not placed:
            for ws in weather:
                ws.block = "weather"
            out.extend(weather)
            placed = True
        if after.strip(" ,.!?:;-"):
            out.append(Segment(after.strip(), lang=s.lang, pause=s.pause, block=s.block))
    if not placed:
        # Insert after greeting (first Polish segment, or after first segment)
        for ws in weather:
            ws.block = "weather"
        idx = next((i + 1 for i, s in enumerate(out) if s.lang == "pl"), min(1, len(out)))
        out = out[:idx] + weather + out[idx:]
    return out


def _tag_main_blocks(segs: list[Segment], expect_riddle: bool) -> list[Segment]:
    """Ensure rewritten main segments retain semantic block tags for telemetry offsets."""
    pl_indices = [i for i, s in enumerate(segs) if s.lang == "pl"]
    middle_pl = set(pl_indices[1:-1]) if len(pl_indices) >= 3 else set()
    skip_next = False
    for i, s in enumerate(segs):
        if skip_next:
            skip_next = False
            continue
        if s.block == "weather_slot":
            continue
        if expect_riddle and s.pause >= 2.0:
            s.block = "riddle"
            if i + 1 < len(segs) and segs[i + 1].block != "weather_slot":
                segs[i + 1].block = "riddle"
                skip_next = True
        elif i in middle_pl:
            s.block = "polish_word"
            if i + 1 < len(segs) and segs[i + 1].lang == "ru":
                segs[i + 1].block = "polish_word"
                skip_next = True
        elif not s.block:
            s.block = "main"
    return segs


class LLMWriter(TextWriter):
    name = "llm"

    def _cache_path(self, work_dir: Path, key_parts: list[Any]) -> Path:
        digest = hashlib.sha256(json.dumps(key_parts, ensure_ascii=False).encode()).hexdigest()[:24]
        cache_dir = work_dir / "text-cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        return cache_dir / f"{digest}.json"

    def _call_cached(self, system: str, prompt: str, cache_file: Optional[Path],
                     expect_pl: bool, min_chars: int, max_chars: int, min_segments: int,
                     ctx: Context, label: str = "llm", model_desc: str = "",
                     llm_provider: str = "", model_id: str = "") -> tuple[list[Segment], str]:
        if cache_file is not None and not ctx.refresh_cache and cache_file.exists():
            try:
                segs = _parse_segments(cache_file.read_text("utf-8"), expect_pl,
                                       min_chars, max_chars, min_segments)
                os.utime(cache_file, None)
                log.info("LLM %s: cache hit (%d segments)", label, len(segs))
                return segs, "cache"
            except Exception:
                pass
        llm = create_llm(self.config.get("llm") or {}, http=ctx.http)
        log.info("LLM %s: requesting %s (%d prompt chars)", label, model_desc or llm.name, len(prompt))
        started = time.monotonic()
        parse_attempts = 2
        rewritten: list[Segment] = []
        for attempt in range(parse_attempts):
            raw = llm.generate(system, prompt, json_mode=True)
            try:
                rewritten = _parse_segments(raw, expect_pl, min_chars, max_chars, min_segments)
                break
            except (ValueError, json.JSONDecodeError) as e:
                if attempt >= parse_attempts - 1:
                    raise
                log.warning("LLM %s returned invalid segments (%s); retrying once", label, e)
        elapsed = time.monotonic() - started
        LLM_DURATION.labels("digest", llm_provider or llm.name, model_id or "default", label).observe(elapsed)
        log.info("LLM %s: ok in %.1fs (%d segments)", label, elapsed, len(rewritten))
        if cache_file is not None:
            payload = [{"lang": s.lang, "text": s.text, "pause": s.pause} for s in rewritten]
            tmp = cache_file.with_suffix(".tmp")
            tmp.write_text(json.dumps({"segments": payload}, ensure_ascii=False, indent=2), "utf-8")
            tmp.replace(cache_file)
        return rewritten, "llm"

    def write(self, segments: list[Segment], ctx: Context,
              work_dir: Optional[Path] = None) -> list[Segment]:
        if not segments:
            return segments

        main_in, weather_in = _split_weather_slot(segments)
        dp = ctx.daypart
        dp_desc = DAYPART_LABELS.get(dp, dp)
        styles = self.options.get("styles") or DEFAULT_STYLES
        style = styles[ctx.today.toordinal() % len(styles)]

        llm_cfg = self.config.get("llm") or {}
        llm_provider = llm_cfg.get("provider", "gemini")
        llm_opts = llm_cfg.get(llm_provider, {}) if isinstance(llm_cfg.get(llm_provider), dict) else {}
        model_id = llm_opts.get("model") or ""
        if not model_id:
            try:
                model_id = getattr(create_llm(llm_cfg, http=ctx.http), "default_model", "")
            except Exception:
                pass
        use_cache = bool(self.options.get("cache", True)) and work_dir is not None

        child = ctx.child
        loc = self.config.get("location") or {}
        city = loc.get("name_prepositional", "Варшаве")
        age = child.get("age", 6)

        # 1. Main script (cached by date + daypart + style + remaining schedule/facts)
        main_out = main_in
        main_status = "skipped"
        main_error = None
        if main_in:
            main_facts = _format_facts(main_in)
            expect_pl = any(s.lang == "pl" for s in main_in)
            min_chars = int(self.options.get("min_chars", 60))
            max_chars = int(self.options.get("max_chars", 3500))
            extra = self.options.get("extra_instructions", "")
            cache_file = self._cache_path(work_dir, [
                "main", ctx.today.isoformat(), dp, style, llm_provider, model_id, extra, main_facts,
            ]) if use_cache and work_dir is not None else None
            system = MAIN_SYSTEM_PROMPT.format(
                name=ctx.name, age=age, city=city, daypart_desc=dp_desc, marker=WEATHER_MARKER,
            )
            prompt = f"Стиль дня: {style}.\n"
            if extra:
                prompt += f"Дополнительно: {extra}\n"
            prompt += f"\nЧерновик ({ctx.today.isoformat()}, {dp}):\n{main_facts}"
            try:
                main_out, main_status = self._call_cached(
                    system, prompt, cache_file, expect_pl, min_chars, max_chars, 3, ctx,
                    label="main", model_desc=f"{llm_provider}/{model_id or 'default'}",
                    llm_provider=llm_provider, model_id=model_id or "default",
                )
            except Exception as e:
                log.warning("LLM main writer failed (%s), falling back to local templates", e)
                main_out = main_in
                main_status = "fallback"
                main_error = _error_record(e, ctx.now.tzinfo)
            LLM_REQUESTS.labels("digest", llm_provider, model_id or "default", "main", main_status).inc()

        # 2. Weather (separate short call, cached by target_date + daypart + weather facts)
        weather_out = weather_in
        weather_status = "skipped"
        weather_error = None
        if weather_in and self.options.get("rewrite_weather", True):
            w_facts = _format_facts(weather_in)
            w_cache = self._cache_path(work_dir, [
                "weather", ctx.target_date.isoformat(), dp, llm_provider, model_id, w_facts,
            ]) if use_cache and work_dir is not None else None
            w_system = WEATHER_SYSTEM_PROMPT.format(
                name=ctx.name, age=age, city=city, daypart_desc=dp_desc,
            )
            w_prompt = f"Исходная сводка погоды:\n{w_facts}"
            try:
                weather_out, weather_status = self._call_cached(
                    w_system, w_prompt, w_cache, False, 15, 600, 1, ctx,
                    label="weather", model_desc=f"{llm_provider}/{model_id or 'default'}",
                    llm_provider=llm_provider, model_id=model_id or "default",
                )
            except Exception as e:
                log.warning("LLM weather writer failed (%s), falling back to template weather", e)
                weather_out = weather_in
                weather_status = "fallback"
                weather_error = _error_record(e, ctx.now.tzinfo)
            LLM_REQUESTS.labels("digest", llm_provider, model_id or "default", "weather", weather_status).inc()

        info: dict[str, Any] = {
            "provider": "llm",
            "llm_provider": llm_provider,
            "model": model_id or None,
            "style": style,
            "main": main_status,
            "weather": weather_status,
            "fallback": main_status == "fallback" or weather_status == "fallback",
        }
        if main_error or weather_error:
            info["errors"] = {k: v for k, v in (("main", main_error), ("weather", weather_error)) if v}
        ctx.extra["writer"] = info
        if main_in and main_status != "fallback":
            _tag_main_blocks(main_out, expect_riddle=any(s.block == "riddle" for s in main_in))

        merged = _merge_weather(main_out, weather_out)
        log.info("Script merged: %d segments (main=%s, weather=%s)", len(merged), main_status, weather_status)
        return merged
