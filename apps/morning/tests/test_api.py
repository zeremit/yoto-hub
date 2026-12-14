import datetime as dt
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from morning.main import create_app
from morning.scheduler import RenderMeta
from morning.service import Settings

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
               config_mtime=r.config_mtime()).save(r.meta_path)


def test_wrong_token_is_404(env):
    client, _ = env
    assert client.get("/wrong/episode.mp3").status_code == 404
    assert client.get("/wrong/episode.txt").status_code == 404


def test_nothing_ready_is_503_and_kicks_render(env):
    client, r = env
    resp = client.get(f"/{TOKEN}/episode.mp3")
    assert resp.status_code == 503
    assert r.wake.is_set()


def test_fresh_episode_served_with_no_store_and_range(env):
    client, r = env
    write_episode(r)
    resp = client.get(f"/{TOKEN}/episode.mp3")
    assert resp.status_code == 200
    assert resp.content.startswith(b"EPISODE")
    assert resp.headers["content-type"] == "audio/mpeg"
    assert "no-store" in resp.headers["cache-control"]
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
    assert body["last_render"]["writer"]["fallback"] is False
    assert body["last_render"]["writer"]["model"] == "gemini-3.8-flash"
    assert body["last_render"]["tts"]["provider"] == "google"
    assert "schedule" in body and "completed" in body["schedule"] and "remaining" in body["schedule"]


def test_short_token_refuses_to_start(tmp_path):
    app = create_app(Settings(config_path=tmp_path / "c.yaml", data_dir=tmp_path, token="short"),
                     start_background=False)
    with pytest.raises(RuntimeError):
        with TestClient(app):
            pass
