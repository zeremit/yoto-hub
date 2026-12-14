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


def make_ctx(day: dt.date, config: dict, http: httpx.Client | None = None,
             hhmm: str = "07:30") -> Context:
    h, m = map(int, hhmm.split(":"))
    now = dt.datetime.combine(day, dt.time(h, m), tzinfo=TZ)
    return Context(today=day, now=now, config=config, rng=random.Random(day.toordinal()),
                   http=http or httpx.Client())


SAMPLE_SEGMENTS = [
    Segment("Доброе утро, Тима! Сегодня суббота, двенадцатое декабря.", lang="ru", pause=0.4, block="greeting"),
    Segment("Dzień dobry, Tymek!", lang="pl", pause=0.8, block="greeting"),
    Segment("Сейчас плюс два градуса, надень тёплую куртку и шапку.", lang="ru", pause=0.9, block="weather"),
    Segment("Загадка: зимой и летом одним цветом.", lang="ru", pause=4.0, block="riddle"),
    Segment("Это ёлка!", lang="ru", pause=0.9, block="riddle"),
]


def _gemini_responder(payload_text: str | list[str], calls: list | None = None, status: int | list[int] = 200):
    idx = {"i": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        i = idx["i"]
        idx["i"] += 1
        if calls is not None:
            calls.append(json.loads(req.content))
        st = status[min(i, len(status) - 1)] if isinstance(status, list) else status
        if st != 200:
            return httpx.Response(st, text="error")
        txt = payload_text[min(i, len(payload_text) - 1)] if isinstance(payload_text, list) else payload_text
        return httpx.Response(200, json={
            "candidates": [{"content": {"parts": [{"text": txt}]}}],
        })

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_default_writer_is_local():
    w = create_writer({})
    assert isinstance(w, LocalWriter)
    ctx = make_ctx(dt.date(2026, 12, 12), {})
    assert w.write(SAMPLE_SEGMENTS, ctx) == SAMPLE_SEGMENTS
    assert ctx.extra["writer"] == {"provider": "local", "fallback": False}


def test_llm_writer_splits_weather_and_caches_independently(tmp_path):
    main_resp = json.dumps({"segments": [
        {"lang": "ru", "text": "Привет, капитан Тима! Суббота, двенадцатое декабря!", "pause": 0.5},
        {"lang": "pl", "text": "Dzień dobry, Tymek!", "pause": 0.7},
        {"lang": "ru", "text": "{{WEATHER}}", "pause": 0.4},
        {"lang": "ru", "text": "Загадка: зимой и летом одним цветом.", "pause": 4.0},
        {"lang": "ru", "text": "Правильно, это ёлка! Отличного дня!", "pause": 0.9},
    ]}, ensure_ascii=False)
    weather_resp1 = json.dumps({"segments": [
        {"lang": "ru", "text": "За бортом плюс два градуса — надевай куртку и шапку!", "pause": 0.9},
    ]}, ensure_ascii=False)
    weather_resp2 = json.dumps({"segments": [
        {"lang": "ru", "text": "Похолодало до минус пяти — утепляйся в комбинезон!", "pause": 0.9},
    ]}, ensure_ascii=False)

    calls = []
    cfg = {
        "child": {"name": "Тима", "age": 6},
        "writer": {"provider": "llm", "llm": {"cache": True}},
        "llm": {"provider": "gemini", "gemini": {"api_key": "k", "model": "gemini-3.8-flash"}},
    }
    client = _gemini_responder([f"```json\n{main_resp}\n```", weather_resp1, weather_resp2], calls)
    ctx = make_ctx(dt.date(2026, 12, 12), cfg, client)
    w = create_writer(cfg)

    out1 = w.write(SAMPLE_SEGMENTS, ctx, work_dir=tmp_path)
    assert ctx.extra["writer"]["main"] == "llm" and ctx.extra["writer"]["weather"] == "llm"
    assert ctx.extra["writer"]["fallback"] is False
    out2 = w.write(SAMPLE_SEGMENTS, ctx, work_dir=tmp_path)
    assert ctx.extra["writer"]["main"] == "cache" and ctx.extra["writer"]["weather"] == "cache"
    assert len(calls) == 2  # 1 main + 1 weather; second run hits both caches
    assert [s.text for s in out1] == [s.text for s in out2]
    assert "плюс два градуса" in out1[2].text
    assert out1[1].lang == "pl" and out1[3].pause == 4.0

    # Weather change calls LLM ONLY for weather (main stays cached!)
    changed = list(SAMPLE_SEGMENTS)
    changed[2] = Segment("Сейчас минус пять градусов, надень комбинезон.", lang="ru", pause=0.9, block="weather")
    out3 = w.write(changed, ctx, work_dir=tmp_path)
    assert len(calls) == 3
    assert "минус пяти" in out3[2].text
    assert out3[0].text == out1[0].text  # main unchanged


def test_llm_writer_independent_fallbacks(tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)
    cfg = {
        "writer": {"provider": "llm"},
        "llm": {"provider": "gemini", "gemini": {"api_key": "k"}},
    }
    w = create_writer(cfg)
    day = dt.date(2026, 12, 12)

    # Main succeeds, weather fails -> main rewritten + template weather placed at {{WEATHER}}
    main_ok = json.dumps({"segments": [
        {"lang": "ru", "text": "Привет, Тима! Это переписанный основной текст!", "pause": 0.4},
        {"lang": "pl", "text": "Dzień dobry, Tymek!", "pause": 0.6},
        {"lang": "ru", "text": "{{WEATHER}}", "pause": 0.4},
        {"lang": "ru", "text": "Хорошего дня и весёлых игр!", "pause": 0.9},
    ]}, ensure_ascii=False)
    ctx = make_ctx(day, cfg, _gemini_responder([main_ok, ""], status=[200, 500]))
    out = w.write(SAMPLE_SEGMENTS, ctx, work_dir=tmp_path)
    assert "переписанный основной" in out[0].text
    assert "плюс два градуса" in out[2].text  # template weather kept
    assert ctx.extra["writer"]["main"] == "llm"
    assert ctx.extra["writer"]["weather"] == "fallback"
    assert ctx.extra["writer"]["fallback"] is True
    w_err = ctx.extra["writer"]["errors"]["weather"]
    assert w_err["at"] and "500" in w_err["message"]

    # Both fail / invalid outputs -> full fallback to SAMPLE_SEGMENTS
    for payload, st in [("not json", 200), ("", 500)]:
        bad_ctx = make_ctx(day, cfg, _gemini_responder([payload, payload], status=[st, st]))
        assert w.write(SAMPLE_SEGMENTS, bad_ctx) == SAMPLE_SEGMENTS

    # Missing API key falls back cleanly
    no_key = {"writer": {"provider": "llm"}, "llm": {"provider": "gemini", "gemini": {}}}
    assert create_writer(no_key).write(SAMPLE_SEGMENTS, make_ctx(day, no_key)) == SAMPLE_SEGMENTS


def test_llm_writer_places_weather_even_if_marker_dropped(tmp_path):
    no_marker = json.dumps({"segments": [
        {"lang": "ru", "text": "Привет, Тима!", "pause": 0.4},
        {"lang": "pl", "text": "Dzień dobry, Tymek!", "pause": 0.6},
        {"lang": "ru", "text": "Хорошего дня и до скорого!", "pause": 0.9},
    ]}, ensure_ascii=False)
    weather_ok = json.dumps({"segments": [
        {"lang": "ru", "text": "Погода чудесная, плюс пять!", "pause": 0.9},
    ]}, ensure_ascii=False)
    cfg = {
        "writer": {"provider": "llm", "llm": {"cache": False, "min_chars": 20}},
        "llm": {"provider": "gemini", "gemini": {"api_key": "k"}},
    }
    out = create_writer(cfg).write(SAMPLE_SEGMENTS, make_ctx(dt.date(2026, 12, 12), cfg,
                                                             _gemini_responder([no_marker, weather_ok])))
    assert out[2].text == "Погода чудесная, плюс пять!"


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

    broken_cfg = {**cfg, "writer": {"provider": "no_such_mod:Nope"}}
    segs_fb = build_segments(broken_cfg, dt.datetime(2026, 12, 12, 7, 30, tzinfo=TZ), work_dir=tmp_path)
    assert any("Тима" in s.text for s in segs_fb)
    assert segs_fb[-1].audio_file == Path(song)


def test_llm_writer_retries_on_503_and_invalid_json(tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)
    main_ok = json.dumps({"segments": [
        {"lang": "ru", "text": "Привет, Тима! Это отличный день!", "pause": 0.4},
        {"lang": "pl", "text": "Dzień dobry, Tymek!", "pause": 0.6},
        {"lang": "ru", "text": "{{WEATHER}}", "pause": 0.4},
        {"lang": "ru", "text": "Хорошего дня!", "pause": 0.9},
    ]}, ensure_ascii=False)
    weather_ok = json.dumps({"segments": [
        {"lang": "ru", "text": "На улице плюс два градуса, надевай куртку.", "pause": 0.9},
    ]}, ensure_ascii=False)

    cfg = {
        "writer": {"provider": "llm", "llm": {"cache": False, "min_chars": 20}},
        "llm": {"provider": "gemini", "gemini": {"api_key": "k"}},
    }
    # Call 1 (main): invalid JSON -> retried -> Call 2 (main): valid JSON
    # Call 3 (weather): 503 -> retried -> Call 4 (weather): 200 valid JSON
    calls = []
    client = _gemini_responder(
        ["{bad json", main_ok, "", weather_ok],
        calls=calls,
        status=[200, 200, 503, 200],
    )
    ctx = make_ctx(dt.date(2026, 12, 12), cfg, client)
    out = create_writer(cfg).write(SAMPLE_SEGMENTS, ctx, work_dir=tmp_path)
    assert len(calls) == 4
    assert ctx.extra["writer"]["fallback"] is False
    assert out[2].text == "На улице плюс два градуса, надевай куртку."


def test_llm_writer_refresh_cache_bypasses_and_updates_cache(tmp_path):
    main1 = json.dumps({"segments": [
        {"lang": "ru", "text": "Первый вариант выпуска для Тимы!", "pause": 0.4},
        {"lang": "pl", "text": "Dzień dobry, Tymek!", "pause": 0.6},
        {"lang": "ru", "text": "{{WEATHER}}", "pause": 0.4},
        {"lang": "ru", "text": "Хорошего дня!", "pause": 0.9},
    ]}, ensure_ascii=False)
    weather1 = json.dumps({"segments": [
        {"lang": "ru", "text": "Погода номер один, плюс два!", "pause": 0.9},
    ]}, ensure_ascii=False)
    main2 = json.dumps({"segments": [
        {"lang": "ru", "text": "Второй свежий вариант для Тимы!", "pause": 0.4},
        {"lang": "pl", "text": "Dzień dobry, Tymek!", "pause": 0.6},
        {"lang": "ru", "text": "{{WEATHER}}", "pause": 0.4},
        {"lang": "ru", "text": "Отличного настроения!", "pause": 0.9},
    ]}, ensure_ascii=False)
    weather2 = json.dumps({"segments": [
        {"lang": "ru", "text": "Погода номер два, плюс два!", "pause": 0.9},
    ]}, ensure_ascii=False)

    calls = []
    cfg = {
        "writer": {"provider": "llm", "llm": {"cache": True, "min_chars": 20}},
        "llm": {"provider": "gemini", "gemini": {"api_key": "k"}},
    }
    client = _gemini_responder([main1, weather1, main2, weather2], calls=calls)
    w = create_writer(cfg)
    day = dt.date(2026, 12, 12)

    # First call populates cache
    out1 = w.write(SAMPLE_SEGMENTS, make_ctx(day, cfg, client), work_dir=tmp_path)
    assert len(calls) == 2 and "Первый" in out1[0].text

    # refresh_cache=True bypasses existing cache and updates it with fresh response
    ctx_fresh = make_ctx(day, cfg, client)
    ctx_fresh.refresh_cache = True
    out2 = w.write(SAMPLE_SEGMENTS, ctx_fresh, work_dir=tmp_path)
    assert len(calls) == 4 and "Второй" in out2[0].text
    assert ctx_fresh.extra["writer"]["main"] == "llm"

    # Subsequent cached call picks up the updated response
    ctx_cached = make_ctx(day, cfg, client)
    out3 = w.write(SAMPLE_SEGMENTS, ctx_cached, work_dir=tmp_path)
    assert len(calls) == 4 and "Второй" in out3[0].text
    assert ctx_cached.extra["writer"]["main"] == "cache"


def test_config_env_default_used_when_env_is_empty(tmp_path, monkeypatch):
    from morning.config import load_config

    p = tmp_path / "c.yaml"
    p.write_text("model: ${GEMINI_MODEL:-gemini-3.8-flash}\n", encoding="utf-8")
    monkeypatch.setenv("GEMINI_MODEL", "")
    assert load_config(p)["model"] == "gemini-3.8-flash"
    monkeypatch.setenv("GEMINI_MODEL", "gemini-4-hydrogen")
    assert load_config(p)["model"] == "gemini-4-hydrogen"
