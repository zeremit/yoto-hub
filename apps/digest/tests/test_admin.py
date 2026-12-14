from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from digest.main import create_app
from digest.service import Settings
from yoto_common.web_auth import AdminAuthConfig

TOKEN = "t" * 32


@pytest.fixture
def admin_env(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        """
child:
  name: Тима
timezone: Europe/Warsaw
llm:
  provider: gemini
  gemini:
    api_key: secret-key
    model: gemini-3.8-flash
    thinking_level: low
writer:
  provider: llm
tts:
  provider: piper
""",
        encoding="utf-8",
    )
    auth = AdminAuthConfig(session_secret="test-secret", dev_password="pw")
    app = create_app(
        Settings(config_path=cfg, data_dir=tmp_path / "data", token=TOKEN),
        start_background=False,
        auth_cfg=auth,
    )
    with TestClient(app) as client:
        yield client, app.state.renderer


def test_admin_requires_auth_and_fails_closed(tmp_path):
    cfg = tmp_path / "c.yaml"
    cfg.write_text("child: {name: Тима}\n", encoding="utf-8")
    app = create_app(
        Settings(config_path=cfg, data_dir=tmp_path / "data", token=TOKEN),
        start_background=False,
        auth_cfg=AdminAuthConfig(),
    )
    with TestClient(app) as c:
        assert c.get("/admin").status_code == 503
        assert c.get("/admin/api/state").status_code == 503


def test_admin_state_save_reset_and_refresh(admin_env, monkeypatch):
    client, r = admin_env

    # Unauthenticated -> redirects page, 401 on API, favicons stay public
    assert client.get("/admin", follow_redirects=False).status_code == 302
    assert client.get("/admin/api/state").status_code == 401
    assert 'rel="icon"' in client.get("/admin/login").text
    assert client.get("/admin/favicon.svg").headers["content-type"].startswith("image/svg+xml")
    assert client.get("/admin/apple-touch-icon.png").content.startswith(b"\x89PNG")
    assert client.get("/favicon.ico").status_code == 200

    # Login
    assert client.post("/admin/auth/dev", data={"password": "pw"}, follow_redirects=False).status_code == 302
    assert client.get("/admin").status_code == 200

    # API state masks secrets cleanly, provides model presets and holiday catalog
    st = client.get("/admin/api/state").json()
    assert "api_key" not in st["config"]["llm"]["gemini"]
    assert st["keys_configured"]["gemini"] is True
    assert "gemini-3.5-flash-lite" in st["config"]["admin"]["models"]["gemini"]
    cat_ids = {h["id"] for h in st["holiday_catalog"]}
    assert {"polish:trzech_kroli", "catholic:boze_cialo", "orthodox:easter"} <= cat_ids

    # Admin HTML exposes holidays checklist, URL-hash tabs, uniform dd/MM/yyyy formatting, and safe transcript box
    html = client.get("/admin").text
    assert 'id="holidaysEditor"' in html
    assert 'hol-note' in html and 'hol-cd' in html
    assert 'TAB_TO_HASH' in html
    assert 'fmtDateTime' in html
    assert 'type="date"' not in html
    assert '<pre id="transcriptBox">' in html

    # Save overrides (models + active model)
    res = client.post("/admin/api/config", json={"sections": {
        "llm": {"provider": "gemini", "gemini": {"model": "gemini-3.5-flash-lite", "thinking_level": "minimal"}},
        "admin": {"models": {"gemini": ["gemini-3.5-flash-lite", "custom-model"]}},
    }})
    assert res.status_code == 200 and res.json()["version"] == 2
    assert r.wake.is_set()

    loaded = r.store.load()
    assert loaded["llm"]["gemini"]["model"] == "gemini-3.5-flash-lite"
    assert loaded["llm"]["gemini"]["api_key"] == "secret-key"

    # Schedule (with holidays and dd/MM/yyyy dated key) and countdown (dd/MM + catalog ID) save cleanly
    sched_res = client.post("/admin/api/config", json={"sections": {
        "schedule": {
            "weekly": {"monday": [{"time": "18:00", "title": "шахматы"}]},
            "dates": {"24/12/2026": [{"title": "гости"}]},
            "holidays": [{"id": "polish:trzech_kroli", "enabled": True, "day_off": True, "note": "Едем гулять!", "countdown_days": 7}],
        },
        "countdown": {
            "window_days": 30,
            "events": [
                {"name": "Новый год", "date": "01/01", "window_days": 14},
                {"name": "Пасха", "name_gen": "Пасхи", "date": "catholic:easter"},
            ],
        },
    }})
    assert sched_res.status_code == 200
    assert "monday" in r.store.load()["schedule"]["weekly"]
    assert "2026-12-24" in r.store.load()["schedule"]["dates"]
    assert r.store.load()["schedule"]["holidays"][0]["id"] == "polish:trzech_kroli"
    assert r.store.load()["schedule"]["holidays"][0]["note"] == "Едем гулять!"
    assert r.store.load()["schedule"]["holidays"][0]["countdown_days"] == 7
    assert r.store.load()["countdown"]["events"][0]["window_days"] == 14

    # Invalid dayparts time, invalid countdown date, bad schedule.dates, and unknown holiday ID -> 422
    bad = client.post("/admin/api/config", json={"section": "dayparts", "data": {"morning": "99:99"}})
    assert bad.status_code == 422
    bad_dates = client.post("/admin/api/config", json={
        "section": "schedule",
        "data": {"weekly": {}, "dates": {"31/02/2026": [{"title": "x"}]}},
    })
    assert bad_dates.status_code == 422
    bad_cd = client.post("/admin/api/config", json={
        "section": "countdown",
        "data": {"window_days": 30, "events": [{"name": "Test", "date": "catholic:no_such"}]},
    })
    assert bad_cd.status_code == 422
    bad_hol = client.post("/admin/api/config", json={
        "section": "schedule",
        "data": {"weekly": {}, "dates": {}, "holidays": [{"id": "mars:day"}]},
    })
    assert bad_hol.status_code == 422

    # Refresh via admin API forwards no-cache
    calls = []

    def fake_render(reason="manual", *, no_cache=False):
        calls.append(no_cache)
        r.transcript.write_text("admin transcript", encoding="utf-8")

    monkeypatch.setattr(r, "render", fake_render)
    rf = client.post("/admin/api/refresh?no-cache=true")
    assert rf.status_code == 200 and rf.json()["transcript"] == "admin transcript"
    assert calls == [True]

    # Reset llm override back to YAML
    assert client.post("/admin/api/config/reset", json={"section": "llm"}).status_code == 200
    assert r.store.load()["llm"]["gemini"]["model"] == "gemini-3.8-flash"

    # Raw DB endpoint lists tables and rows
    db = client.get("/admin/api/db")
    assert db.status_code == 200
    names = {t["name"] for t in db.json()["tables"]}
    assert names == {"config_overrides", "store_meta"}
