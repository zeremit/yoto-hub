"""LLM-powered morning script writer with disk caching and local fallback.

Takes verified factual segments from the blocks (date, weather, schedule,
countdown, Polish word, riddle) and rewrites them into a fresh daily script
while keeping Polish phrases tagged with `lang="pl"`.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path
from typing import Any, Optional

from morning.core import Context, Segment
from morning.writer import TextWriter
from yoto_common.llm import create_llm

log = logging.getLogger(__name__)

DEFAULT_STYLES = [
    "тёплый и весёлый ведущий детского утреннего радио",
    "добрый сказочник, который описывает обычный день как маленькое приключение",
    "капитан уютного звездолёта, готовящий экипаж к утреннему старту",
    "любознательный исследователь природы и следопыт",
    "весёлый старший друг, который бодрит и смешит по утрам",
]

SYSTEM_PROMPT = """\
Ты пишешь утренний аудиовыпуск «Доброе утро» для мальчика ({name}, {age} лет).
Семья говорит по-русски и живёт в Польше ({city}), поэтому в выпуске есть польские фразы.

Правила:
1. Сохрани ВСЕ факты из исходного черновика без искажений: день недели, дату, температуру, \
советы по одежде, расписание (время, педагог, что взять), обратный отсчёт, польское слово дня \
с переводом и примером, загадку и ответ на неё. Не придумывай новых событий, дел или фактов!
2. Перепиши русские связки и подводки живо, тепло и по-новому, в заданном стиле дня. \
Короткие фразы, понятные ребёнку {age} лет, без сарказма и сложных слов.
3. Длина текста — примерно как в черновике (1.5–2 минуты речи).
4. Все русские числа, даты, время и градусы пиши ТОЛЬКО словами (как в черновике), без цифр.
5. Все польские слова, имя по-польски и польские примеры ОБЯЗАТЕЛЬНО выноси в отдельные \
сегменты с `"lang": "pl"` и не меняй их польское написание — их озвучивает польский голос.
6. Если в черновике есть загадка с паузой на обдумывание, поставь `"pause": 4.0` после вопроса \
(или слова «Подумай…»), прежде чем назвать ответ.
7. Верни ТОЛЬКО валидный JSON вида:
{{"segments": [{{"lang": "ru", "text": "...", "pause": 0.5}}, {{"lang": "pl", "text": "...", "pause": 0.6}}]}}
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


def _parse_segments(raw: str, expect_pl: bool, min_chars: int, max_chars: int) -> list[Segment]:
    cleaned = _FENCE_RE.sub("", raw.strip())
    data = json.loads(cleaned)
    items = data.get("segments") if isinstance(data, dict) else data
    if not isinstance(items, list) or len(items) < 3:
        raise ValueError("LLM output must contain at least 3 segments")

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
        pause = float(item.get("pause", 0.5))
        pause = max(0.0, min(pause, 8.0))
        out.append(Segment(text=text, lang=lang, pause=pause))
        total_chars += len(text)
        if lang == "pl":
            has_pl = True

    if not (min_chars <= total_chars <= max_chars):
        raise ValueError(f"Episode length out of bounds: {total_chars} chars")
    if expect_pl and not has_pl:
        raise ValueError("LLM output dropped Polish segments")
    return out


class LLMWriter(TextWriter):
    name = "llm"

    def _cache_path(self, work_dir: Path, key_parts: list[Any]) -> Path:
        digest = hashlib.sha256(json.dumps(key_parts, ensure_ascii=False).encode()).hexdigest()[:24]
        cache_dir = work_dir / "text-cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        return cache_dir / f"{digest}.json"

    def write(self, segments: list[Segment], ctx: Context,
              work_dir: Optional[Path] = None) -> list[Segment]:
        if not segments:
            return segments

        facts = _format_facts(segments)
        expect_pl = any(s.lang == "pl" for s in segments)
        min_chars = int(self.options.get("min_chars", 80))
        max_chars = int(self.options.get("max_chars", 3500))
        styles = self.options.get("styles") or DEFAULT_STYLES
        style = styles[ctx.today.toordinal() % len(styles)]

        llm_cfg = self.config.get("llm") or {}
        llm_provider = llm_cfg.get("provider", "gemini")
        llm_opts = llm_cfg.get(llm_provider, {}) if isinstance(llm_cfg.get(llm_provider), dict) else {}
        model_id = llm_opts.get("model", "")

        use_cache = bool(self.options.get("cache", True)) and work_dir is not None
        cache_file = None
        if use_cache and work_dir is not None:
            cache_file = self._cache_path(work_dir, [
                ctx.today.isoformat(), style, llm_provider, model_id,
                self.options.get("extra_instructions", ""), facts,
            ])
            if cache_file.exists():
                try:
                    return _parse_segments(cache_file.read_text("utf-8"), expect_pl, min_chars, max_chars)
                except Exception:
                    pass

        child = ctx.child
        loc = self.config.get("location") or {}
        system = SYSTEM_PROMPT.format(
            name=ctx.name,
            age=child.get("age", 6),
            city=loc.get("name_prepositional", "Варшаве"),
        )
        extra = self.options.get("extra_instructions", "")
        prompt = f"Стиль сегодняшнего выпуска: {style}.\n"
        if extra:
            prompt += f"Дополнительно: {extra}\n"
        prompt += f"\nЧерновик с фактами на сегодня ({ctx.today.isoformat()}):\n{facts}"

        try:
            llm = create_llm(llm_cfg, http=ctx.http)
            raw = llm.generate(system, prompt, json_mode=True)
            rewritten = _parse_segments(raw, expect_pl, min_chars, max_chars)
            if cache_file is not None:
                payload = [{"lang": s.lang, "text": s.text, "pause": s.pause} for s in rewritten]
                tmp = cache_file.with_suffix(".tmp")
                tmp.write_text(json.dumps({"segments": payload}, ensure_ascii=False, indent=2), "utf-8")
                tmp.replace(cache_file)
            return rewritten
        except Exception as e:
            log.warning("LLM writer failed (%s), falling back to local templates", e)
            return segments
