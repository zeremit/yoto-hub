from __future__ import annotations

import datetime as dt
import json
import random
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from morning.core import Context, Segment
from morning.episode import build_segments
from morning.writer import LocalWriter, TextWriter, create_writer

TZ = ZoneInfo("Europe/Warsaw")


def make_ctx(day: dt.date, config: dict, http: httpx.Client | None = None) -> Context:
    now = dt.datetime.combine(day, dt.time(7, 30), tzinfo=TZ)
    return Context(today=day, now=now, config=config, rng=random.Random(day.toordinal()),
                   http=http or httpx.Client())


SAMPLE_SEGMENTS = [
    Segment("Доброе утро, Тима! Сегодня суббота, двенадцатое декабря.", lang="ru", pause=0.4),
    Segment("Dzień dobry, Tymek!", lang="pl", pause=0.8),
    Segment("Сейчас плюс два градуса, надень тёплую куртку и шапку.", lang="ru", pause=0.9),
    Segment("Загадка: зимой и летом одним цветом.", lang="ru", pause=4.0),
    Segment("Это ёлка!", lang="ru", pause=0.9),
]


def _gemini_responder(payload_text: str, calls: list | None = None, status: int = 200):
    def handler(req: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(json.loads(req.content))
        if status != 200:
            return httpx.Response(status, text="error")
        return httpx.Response(200, json={
            "candidates": [{"content": {"parts": [{"text": payload_text}]}}],
        })
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_default_writer_is_local():
    w = create_writer({})
    assert isinstance(w, LocalWriter)
    ctx = make_ctx(dt.date(2026, 12, 12), {})
    assert w.write(SAMPLE_SEGMENTS, ctx) == SAMPLE_SEGMENTS


def test_llm_writer_rewrites_and_caches(tmp_path):
    good = json.dumps({"segments": [
        {"lang": "ru", "text": "Привет, капитан Тима! Начинаем субботний полёт двенадцатого декабря!", "pause": 0.5},
        {"lang": "pl", "text": "Dzień dobry, Tymek!", "pause": 0.7},
        {"lang": "ru", "text": "За бортом плюс два градуса, надевай куртку и шапку. Загадка: зимой и летом одним цветом.", "pause": 4.0},
        {"lang": "ru", "text": "Правильно, это ёлка! Отличного дня!", "pause": 0.9},
    ]}, ensure_ascii=False)
    wrapped = f"```json\n{good}\n```"
    calls = []
    cfg = {
        "child": {"name": "Тима", "age": 6},
        "writer": {"provider": "llm", "llm": {"cache": True}},
        "llm": {"provider": "gemini", "gemini": {"api_key": "k", "model": "gemini-2.5-flash"}},
    }
    ctx = make_ctx(dt.date(2026, 12, 12), cfg, _gemini_responder(wrapped, calls))
    w = create_writer(cfg)

    out1 = w.write(SAMPLE_SEGMENTS, ctx, work_dir=tmp_path)
    out2 = w.write(SAMPLE_SEGMENTS, ctx, work_dir=tmp_path)
    assert len(calls) == 1  # second call served from disk cache
    assert [s.text for s in out1] == [s.text for s in out2]
    assert out1[1].lang == "pl" and out1[2].pause == 4.0

    # Changing facts (e.g. weather) invalidates cache
    changed = list(SAMPLE_SEGMENTS)
    changed[2] = Segment("Сейчас минус пять градусов, надень комбинезон.", lang="ru", pause=0.9)
    w.write(changed, ctx, work_dir=tmp_path)
    assert len(calls) == 2


def test_llm_writer_falls_back_on_errors_and_bad_outputs(tmp_path):
    cfg = {
        "writer": {"provider": "llm"},
        "llm": {"provider": "gemini", "gemini": {"api_key": "k"}},
    }
    w = create_writer(cfg)
    day = dt.date(2026, 12, 12)

    bad_payloads = [
        ("not json", 200),
        (json.dumps({"segments": [{"lang": "ru", "text": "Коротко"}]}, ensure_ascii=False), 200),
        (json.dumps({"segments": [
            {"lang": "ru", "text": "Очень длинный текст без польского языка для проверки валидации сегментов.", "pause": 0.5},
            {"lang": "ru", "text": "Продолжаем говорить только по-русски и забыли польский.", "pause": 0.5},
            {"lang": "ru", "text": "Хорошего дня, Тима!", "pause": 0.5},
        ]}, ensure_ascii=False), 200),
        (json.dumps({"segments": [
            {"lang": "ru", "text": "Мало", "pause": 0.5},
            {"lang": "pl", "text": "Dzień dobry", "pause": 0.5},
            {"lang": "ru", "text": "Пока", "pause": 0.5},
        ]}, ensure_ascii=False), 200),  # below min_chars
        ("", 500),
    ]
    for payload, status in bad_payloads:
        ctx = make_ctx(day, cfg, _gemini_responder(payload, status=status))
        assert w.write(SAMPLE_SEGMENTS, ctx, work_dir=tmp_path) == SAMPLE_SEGMENTS

    # Missing API key also falls back cleanly
    no_key_cfg = {"writer": {"provider": "llm"}, "llm": {"provider": "gemini", "gemini": {}}}
    assert create_writer(no_key_cfg).write(SAMPLE_SEGMENTS, make_ctx(day, no_key_cfg)) == SAMPLE_SEGMENTS


class CustomTestWriter(TextWriter):
    def write(self, segments, ctx, work_dir=None):
        return [Segment("CUSTOM", lang="ru")] + segments


def test_episode_preserves_music_and_falls_back_on_broken_writer(tmp_path):
    music_dir = tmp_path / "music"
    music_dir.mkdir()
    song = music_dir / "song.mp3"
    song.write_bytes(b"MP3")

    cfg = {
        "child": {"name": "Тима"},
        "blocks": ["greeting", "music"],
        "music": {"dir": str(music_dir), "announce": False},
        "writer": {"provider": f"{__name__}:CustomTestWriter"},
    }
    segs = build_segments(cfg, dt.datetime(2026, 12, 12, 7, 30, tzinfo=TZ), work_dir=tmp_path)
    assert segs[0].text == "CUSTOM"
    assert segs[-1].audio_file == Path(song)

    # Unknown writer module -> logs and falls back to local templates
    broken_cfg = {**cfg, "writer": {"provider": "no_such_mod:Nope"}}
    segs_fb = build_segments(broken_cfg, dt.datetime(2026, 12, 12, 7, 30, tzinfo=TZ), work_dir=tmp_path)
    assert any("Тима" in s.text for s in segs_fb)
    assert segs_fb[-1].audio_file == Path(song)


def test_config_env_default_used_when_env_is_empty(tmp_path, monkeypatch):
    from morning.config import load_config

    p = tmp_path / "c.yaml"
    p.write_text("model: ${GEMINI_MODEL:-gemini-2.5-flash}\n", encoding="utf-8")
    monkeypatch.setenv("GEMINI_MODEL", "")
    assert load_config(p)["model"] == "gemini-2.5-flash"
    monkeypatch.setenv("GEMINI_MODEL", "gemini-2.5-pro")
    assert load_config(p)["model"] == "gemini-2.5-pro"
