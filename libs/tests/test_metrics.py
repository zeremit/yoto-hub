from __future__ import annotations

from pathlib import Path

from prometheus_client import REGISTRY

from yoto_common import metrics as M
from yoto_common.tts import TTSProvider


class _DummyTTS(TTSProvider):
    name = "dummy"

    def _synthesize(self, text: str, lang: str, out_path: Path) -> None:
        out_path.write_bytes(b"RIFFdemo")


def _val(metric_name: str, labels: dict[str, str]) -> float:
    return REGISTRY.get_sample_value(metric_name, labels) or 0.0


def test_tts_metrics_track_only_uncached_chars(tmp_path):
    tts = _DummyTTS({}, tmp_path)
    tts.metrics_app = "test_tts_app"

    before_syn = _val("yoto_tts_segments_total", {"app": "test_tts_app", "provider": "dummy", "lang": "ru", "outcome": "synthesized"})
    before_hit = _val("yoto_tts_segments_total", {"app": "test_tts_app", "provider": "dummy", "lang": "ru", "outcome": "cache"})
    before_chars = _val("yoto_tts_chars_total", {"app": "test_tts_app", "provider": "dummy", "lang": "ru"})

    tts.synthesize("Привет", "ru")
    tts.synthesize("Привет", "ru")  # cache hit -> no extra chars

    assert _val("yoto_tts_segments_total", {"app": "test_tts_app", "provider": "dummy", "lang": "ru", "outcome": "synthesized"}) == before_syn + 1
    assert _val("yoto_tts_segments_total", {"app": "test_tts_app", "provider": "dummy", "lang": "ru", "outcome": "cache"}) == before_hit + 1
    assert _val("yoto_tts_chars_total", {"app": "test_tts_app", "provider": "dummy", "lang": "ru"}) == before_chars + len("Привет")


def test_metrics_server_wiring_and_wsgi_output(monkeypatch):
    from io import BytesIO
    from prometheus_client import REGISTRY, make_wsgi_app

    assert M.start_metrics_server(0) is None

    calls = []
    monkeypatch.setattr(M, "start_http_server", lambda port, addr="0.0.0.0", registry=None: calls.append((port, addr, registry)) or ("srv", "thr"))
    assert M.start_metrics_server(9108) == ("srv", "thr")
    assert calls == [(9108, "0.0.0.0", REGISTRY)]

    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)

    app = make_wsgi_app(REGISTRY)
    body = b"".join(app({"REQUEST_METHOD": "GET", "PATH_INFO": "/metrics", "QUERY_STRING": "", "wsgi.input": BytesIO()}, start_response)).decode("utf-8")
    assert captured["status"].startswith("200")
    assert "yoto_tts_segments_total" in body
