import datetime as dt
import os
import time
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from digest.main import create_app
from digest.scheduler import RenderMeta
from digest.service import Settings

TOKEN = "t" * 32
TZ = ZoneInfo("Europe/Warsaw")


@pytest.fixture
def env(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text("child: {name: Тима}\ntimezone: Europe/Warsaw\n", encoding="utf-8")
    app = create_app(Settings(config_path=cfg, data_dir=tmp_path / "data", token=TOKEN),
                     start_background=False)
    with TestClient(app) as client:
        yield client, app.state.renderer


def write_episode(r, day_offset=0, payload=b"EPISODE" * 100):
    r.episode.write_bytes(payload)
    when = dt.datetime.now(TZ) + dt.timedelta(days=day_offset)
    RenderMeta(rendered_at=when.isoformat(), render_seconds=1.0,
               config_mtime=r.config_mtime(),
               block_offsets=[{"block": "weather", "start": 0.5, "end": 15.0}]).save(r.meta_path)


def test_wrong_token_is_404(env):
    client, _ = env
    assert client.get("/wrong/episode.mp3").status_code == 404
    assert client.get("/wrong/episode.txt").status_code == 404


def test_nothing_ready_is_503_and_kicks_render(env):
    client, r = env
    resp = client.get(f"/{TOKEN}/episode.mp3")
    assert resp.status_code == 503
    assert r.wake.is_set()


def test_fresh_episode_served_with_revalidation_and_range(env):
    client, r = env
    write_episode(r)
    resp = client.get(f"/{TOKEN}/episode.mp3")
    assert resp.status_code == 200
    assert resp.content.startswith(b"EPISODE")
    assert resp.headers["content-type"] == "audio/mpeg"
    assert "no-cache" in resp.headers["cache-control"]
    assert "etag" in resp.headers
    assert not r.wake.is_set()
    ranged = client.get(f"/{TOKEN}/episode.mp3", headers={"Range": "bytes=0-6"})
    assert ranged.status_code == 206 and ranged.content == b"EPISODE"
    assert client.head(f"/{TOKEN}/episode.mp3").status_code == 200


def test_stale_episode_serves_fallback_without_waiting(env):
    client, r = env
    write_episode(r, day_offset=-1)
    r.fallback.write_bytes(b"FALLBACK")
    resp = client.get(f"/{TOKEN}/episode.mp3")
    assert resp.status_code == 200 and resp.content == b"FALLBACK"
    assert "no-store" in resp.headers["cache-control"]
    assert r.wake.is_set()


def test_health(env):
    client, r = env
    assert client.get("/health").json()["fresh"] is False
    write_episode(r)
    h = client.get("/health").json()
    assert h["fresh"] is True and h["render_seconds"] == 1.0 and h["next_render"]
    assert h["daypart"] in {"morning", "day", "evening", "night"}


def test_state_endpoint(env):
    client, r = env
    assert client.get("/wrong/state").status_code == 404
    empty = client.get(f"/{TOKEN}/state").json()
    assert empty["serving"] is None and empty["last_render"] is None

    # Stale episode + fallback ready -> state shows serving=fallback
    write_episode(r, day_offset=-1)
    r.fallback.write_bytes(b"FALLBACK")
    stale = client.get(f"/{TOKEN}/state").json()
    assert stale["serving"] == "fallback" and stale["last_render"]["fresh"] is False

    # Fresh episode + saved writer/tts state
    write_episode(r)
    r._save_state({
        "weather": {"mode": "current", "temp": 2.0},
        "writer": {"provider": "llm", "llm_provider": "gemini", "model": "gemini-3.8-flash",
                   "main": "llm", "weather": "cache", "fallback": False},
        "tts": {"provider": "google", "voices": {"ru": "ru-RU-Wavenet-A", "pl": "pl-PL-Wavenet-F"}},
    })
    body = client.get(f"/{TOKEN}/state").json()
    assert body["serving"] == "episode"
    assert body["daypart"] in {"morning", "day", "evening", "night"}
    assert body["last_render"]["fresh"] is True
    assert body["last_render"]["block_offsets"] == [{"block": "weather", "start": 0.5, "end": 15.0}]
    assert body["last_render"]["writer"]["fallback"] is False
    assert body["last_render"]["writer"]["model"] == "gemini-3.8-flash"
    assert body["last_render"]["tts"]["provider"] == "google"
    assert body["last_error"] is None and body["last_error_at"] is None
    assert "schedule" in body and "completed" in body["schedule"] and "remaining" in body["schedule"]


def test_short_token_refuses_to_start(tmp_path):
    app = create_app(Settings(config_path=tmp_path / "c.yaml", data_dir=tmp_path, token="short"),
                     start_background=False)
    with pytest.raises(RuntimeError):
        with TestClient(app):
            pass


def test_prune_cache_cleans_old_tts_and_text_cache(env):
    _, r = env
    tts_dir = r.settings.data_dir / "tts-cache" / "google"
    text_dir = r.settings.data_dir / "text-cache"
    tts_dir.mkdir(parents=True)
    text_dir.mkdir(parents=True)

    old_wav = tts_dir / "old.wav"
    fresh_wav = tts_dir / "fresh.wav"
    old_json = text_dir / "old.json"
    fresh_json = text_dir / "fresh.json"
    for p in (old_wav, fresh_wav, old_json, fresh_json):
        p.write_text("x", encoding="utf-8")

    old_ts = time.time() - 20 * 86400
    os.utime(old_wav, (old_ts, old_ts))
    os.utime(old_json, (old_ts, old_ts))

    assert r.prune_cache({"render": {"cache_days": 0}}) == 0
    assert old_wav.exists() and old_json.exists()

    assert r.prune_cache({"render": {"cache_days": 14}}) == 2
    assert not old_wav.exists() and not old_json.exists()
    assert fresh_wav.exists() and fresh_json.exists()


def test_refresh_no_cache_query_param(env, monkeypatch):
    client, r = env
    seen = []

    def fake_render(reason="manual", *, no_cache=False):
        seen.append((reason, no_cache))
        r.transcript.write_text("ok", encoding="utf-8")

    monkeypatch.setattr(r, "render", fake_render)
    assert client.get(f"/{TOKEN}/refresh").status_code == 200
    assert client.get(f"/{TOKEN}/refresh?no-cache=true").status_code == 200
    assert seen == [("manual", False), ("manual", True)]


def test_prometheus_metrics_separate_port_and_token_safety(tmp_path, monkeypatch):
    from io import BytesIO
    from prometheus_client import REGISTRY, make_wsgi_app

    import digest.main as main_mod
    from yoto_common.metrics import render_latest

    lifecycle: list[tuple[str, int]] = []

    class _FakeServer:
        server_address = ("0.0.0.0", 9108)

        def shutdown(self):
            lifecycle.append(("shutdown", 9108))

        def server_close(self):
            lifecycle.append(("close", 9108))

    monkeypatch.setattr(main_mod, "start_metrics_server", lambda port: lifecycle.append(("start", port)) or (_FakeServer(), None))

    cfg = tmp_path / "config.yaml"
    cfg.write_text("child: {name: Тима}\ntimezone: Europe/Warsaw\n", encoding="utf-8")
    app = create_app(
        Settings(config_path=cfg, data_dir=tmp_path / "data", token=TOKEN, metrics_port=9108),
        start_background=False,
    )
    with TestClient(app) as client:
        r = app.state.renderer
        # Main :8080 app must not expose /metrics
        assert client.get("/metrics").status_code == 404

        # 503 when nothing ready, then fresh episode GET + Range 206
        assert client.get(f"/{TOKEN}/episode.mp3").status_code == 503
        write_episode(r)
        assert client.get(f"/{TOKEN}/episode.mp3").status_code == 200
        assert client.get(f"/{TOKEN}/episode.mp3", headers={"Range": "bytes=0-6"}).status_code == 206

        # Separate port WSGI endpoint exposes Prometheus metrics cleanly without leaking raw TOKEN
        captured = {}
        wsgi_app = make_wsgi_app(REGISTRY)
        body = b"".join(
            wsgi_app(
                {"REQUEST_METHOD": "GET", "PATH_INFO": "/metrics", "QUERY_STRING": "", "wsgi.input": BytesIO()},
                lambda st, hdr: captured.update({"status": st, "headers": dict(hdr)}),
            )
        ).decode("utf-8")
        assert captured["status"].startswith("200")
        assert TOKEN not in body
        assert 'yoto_episode_fresh{app="digest"} 1.0' in body
        assert 'yoto_playback_requests_total{app="digest",file="episode",method="GET",status="200"}' in body
        assert 'yoto_playback_requests_total{app="digest",file="episode",method="GET",status="206"}' in body
        assert 'yoto_playback_requests_total{app="digest",file="none",method="GET",status="503"}' in body
        assert 'route="/{token}/episode.mp3"' in body
        assert "yoto_playback_last_request_timestamp_seconds" in render_latest().decode("utf-8")

    assert lifecycle == [("start", 9108), ("shutdown", 9108), ("close", 9108)]
