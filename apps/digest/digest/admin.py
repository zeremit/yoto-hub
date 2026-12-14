"""Admin API and web UI router for /admin."""

from __future__ import annotations

import copy
import datetime as dt
from pathlib import Path
from typing import Any, Callable, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse

from digest.daypart import parse_hhmm
from digest.episode import tz_of
from digest.service import Renderer
from digest.store import ALLOWED_SECTIONS, _strip_secrets
from yoto_common.holidays import get_holiday, is_valid_date_spec, parse_explicit_date, serialize_catalog
from yoto_common.web_auth import AdminAuthConfig, read_session, require_session

NO_CACHE = {"Cache-Control": "no-store, max-age=0"}
ADMIN_HTML = Path(__file__).with_name("admin.html")

DEFAULT_MODELS = {
    "gemini": [
        "gemini-3.5-flash-lite",
        "gemini-3.8-flash",
        "gemini-3.1-flash-lite",
        "gemini-3.6-flash",
    ],
    "openai": [
        "gpt-4o-mini",
        "gpt-4.1-mini",
    ],
}


def _validate_countdown_date(raw: Any, config: dict[str, Any] | None = None) -> str:
    s = str(raw or "").strip()
    if not is_valid_date_spec(s, config):
        raise ValueError("expected dd/MM, dd/MM/yyyy, MM-DD, YYYY-MM-DD, <tradition>:<slug>, or easter[±N]")
    return s


def _validate_non_negative_int(value: Any, field_name: str) -> None:
    if value in (None, ""):
        return
    try:
        if int(value) < 0:
            raise ValueError("must be >= 0")
    except (ValueError, TypeError) as e:
        raise HTTPException(status_code=422, detail=f"Invalid {field_name}: {e}") from e


def _validate_section(section: str, data: Any, config: dict[str, Any] | None = None) -> Any:
    if section not in ALLOWED_SECTIONS:
        raise HTTPException(status_code=400, detail=f"Unsupported section: {section}")
    if section == "dayparts":
        if not isinstance(data, dict):
            raise HTTPException(status_code=422, detail="dayparts must be an object")
        for k, v in data.items():
            try:
                parse_hhmm(str(v))
            except ValueError as e:
                raise HTTPException(status_code=422, detail=f"Invalid time in dayparts.{k}: {e}") from e
    elif section == "render":
        if not isinstance(data, dict):
            raise HTTPException(status_code=422, detail="render must be an object")
        for key in ("daily_at", "daytime_end"):
            if key in data and data[key] != "":
                try:
                    parse_hhmm(str(data[key]))
                except ValueError as e:
                    raise HTTPException(status_code=422, detail=f"Invalid time in render.{key}: {e}") from e
        win = data.get("window")
        if isinstance(win, dict):
            for key in ("start", "end"):
                if key in win and win[key] != "":
                    try:
                        parse_hhmm(str(win[key]))
                    except ValueError as e:
                        raise HTTPException(status_code=422, detail=f"Invalid time in render.window.{key}: {e}") from e
    elif section == "countdown":
        if not isinstance(data, dict):
            raise HTTPException(status_code=422, detail="countdown must be an object")
        _validate_non_negative_int(data.get("window_days"), "countdown.window_days")
        events = data.get("events", [])
        if not isinstance(events, list):
            raise HTTPException(status_code=422, detail="countdown.events must be a list")
        for idx, ev in enumerate(events):
            if not isinstance(ev, dict) or not str(ev.get("name", "")).strip():
                raise HTTPException(status_code=422, detail=f"countdown.events[{idx}] must have name")
            try:
                _validate_countdown_date(ev.get("date"), config)
            except ValueError as e:
                raise HTTPException(status_code=422, detail=f"Invalid date in countdown.events[{idx}]: {e}") from e
            _validate_non_negative_int(ev.get("window_days"), f"countdown.events[{idx}].window_days")
    elif section == "schedule":
        if not isinstance(data, dict):
            raise HTTPException(status_code=422, detail="schedule must be an object")
        raw_dates = data.get("dates")
        if raw_dates is not None:
            if not isinstance(raw_dates, dict):
                raise HTTPException(status_code=422, detail="schedule.dates must be an object")
            normalized_dates: dict[str, Any] = {}
            for raw_key, entry in raw_dates.items():
                try:
                    parsed = parse_explicit_date(str(raw_key))
                except ValueError as e:
                    raise HTTPException(status_code=422, detail=f"Invalid date in schedule.dates[{raw_key!r}]: {e}") from e
                if parsed is None:
                    raise HTTPException(status_code=422, detail=f"Invalid date in schedule.dates[{raw_key!r}]: expected dd/MM/yyyy or YYYY-MM-DD")
                normalized_dates[parsed.isoformat()] = entry
            data = {**data, "dates": normalized_dates}
        holidays = data.get("holidays")
        if holidays is not None:
            if not isinstance(holidays, list):
                raise HTTPException(status_code=422, detail="schedule.holidays must be a list")
            for idx, item in enumerate(holidays):
                if not isinstance(item, dict) or not str(item.get("id", "")).strip():
                    raise HTTPException(status_code=422, detail=f"schedule.holidays[{idx}] must have id")
                h_id = str(item["id"]).strip()
                if get_holiday(h_id, config) is None:
                    raise HTTPException(status_code=422, detail=f"Unknown holiday id in schedule.holidays[{idx}]: {h_id}")
                _validate_non_negative_int(item.get("notify_days"), f"schedule.holidays[{idx}].notify_days")
                _validate_non_negative_int(item.get("countdown_days"), f"schedule.holidays[{idx}].countdown_days")
    elif section == "holidays":
        if not isinstance(data, dict):
            raise HTTPException(status_code=422, detail="holidays must be an object")
        provs = data.get("providers")
        if provs is not None and (not isinstance(provs, list) or not all(isinstance(p, str) for p in provs)):
            raise HTTPException(status_code=422, detail="holidays.providers must be a list of strings")
    elif section in ("llm", "writer", "tts", "admin") and not isinstance(data, dict):
        raise HTTPException(status_code=422, detail=f"{section} must be an object")
    return data


def _effective_config_for_ui(raw_cfg: dict[str, Any]) -> tuple[dict[str, Any], dict[str, bool]]:
    llm = raw_cfg.get("llm") or {}
    tts = raw_cfg.get("tts") or {}
    keys_configured = {
        "gemini": bool((llm.get("gemini") or {}).get("api_key")),
        "openai": bool((llm.get("openai") or {}).get("api_key")),
        "google_tts": bool((tts.get("google") or {}).get("api_key")),
    }
    safe = _strip_secrets(raw_cfg)
    admin_cfg = copy.deepcopy(safe.get("admin") or {})
    models = copy.deepcopy(DEFAULT_MODELS)
    if isinstance(admin_cfg.get("models"), dict):
        for prov, lst in admin_cfg["models"].items():
            if isinstance(lst, list) and lst:
                models[prov] = [str(m).strip() for m in lst if str(m).strip()]
    # Ensure currently configured model is present in its provider list
    for prov in ("gemini", "openai"):
        cur = str(((safe.get("llm") or {}).get(prov) or {}).get("model") or "").strip()
        if cur and cur not in models.setdefault(prov, []):
            models[prov].insert(0, cur)
    admin_cfg["models"] = models
    safe["admin"] = admin_cfg
    return safe, keys_configured


def create_admin_router(renderer: Renderer, auth_cfg_fn: Callable[[], AdminAuthConfig]) -> APIRouter:
    router = APIRouter()

    @router.get("/admin", response_class=HTMLResponse)
    def admin_page(request: Request):
        cfg = auth_cfg_fn()
        if not cfg.enabled:
            raise HTTPException(status_code=503, detail="Admin auth is not configured")
        if read_session(request, cfg) is None:
            return RedirectResponse(cfg.path_for("/admin/login"), status_code=302)
        return HTMLResponse(ADMIN_HTML.read_text(encoding="utf-8"), headers=NO_CACHE)

    @router.get("/admin/api/state")
    def admin_state(request: Request):
        session = require_session(request, auth_cfg_fn())
        raw_cfg = renderer.store.load()
        safe_cfg, keys = _effective_config_for_ui(raw_cfg)
        today = dt.datetime.now(tz_of(raw_cfg)).date()
        transcript = renderer.transcript.read_text(encoding="utf-8") if renderer.transcript.exists() else ""
        return JSONResponse({
            "user": {"email": session.get("email"), "name": session.get("name")},
            "state": renderer.state(),
            "health": renderer.health(),
            "transcript": transcript,
            "config": safe_cfg,
            "holiday_catalog": serialize_catalog(today, raw_cfg),
            "overrides": sorted(renderer.store.overrides().keys()),
            "keys_configured": keys,
        }, headers=NO_CACHE)

    @router.post("/admin/api/config")
    async def admin_save_config(request: Request):
        require_session(request, auth_cfg_fn())
        body = await request.json()
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="Expected JSON object")
        updates = body.get("sections") if "sections" in body else {body.get("section"): body.get("data")}
        if not isinstance(updates, dict) or not updates:
            raise HTTPException(status_code=400, detail="Missing section data")
        eff_cfg = renderer.store.load()
        if isinstance(updates.get("holidays"), dict):
            eff_cfg["holidays"] = updates["holidays"]
        ordered = sorted(updates.items(), key=lambda kv: 0 if kv[0] == "holidays" else 1)
        validated_updates: list[tuple[str, Any]] = []
        for section, data in ordered:
            if not isinstance(section, str):
                raise HTTPException(status_code=400, detail="Invalid section name")
            validated_updates.append((section, _validate_section(section, data, eff_cfg)))
        ver = 0
        for section, validated in validated_updates:
            ver = renderer.store.save_section(section, validated)
        renderer.kick()
        return {"ok": True, "version": ver}

    @router.post("/admin/api/config/reset")
    async def admin_reset_config(request: Request):
        require_session(request, auth_cfg_fn())
        body: dict[str, Any] = {}
        try:
            raw = await request.json()
            if isinstance(raw, dict):
                body = raw
        except Exception:
            pass
        section: Optional[str] = body.get("section")
        if section is not None and section not in ALLOWED_SECTIONS:
            raise HTTPException(status_code=400, detail=f"Unsupported section: {section}")
        ver = renderer.store.reset_section(section)
        renderer.kick()
        return {"ok": True, "version": ver}

    @router.post("/admin/api/refresh")
    def admin_refresh(request: Request, no_cache: bool = Query(False, alias="no-cache")):
        require_session(request, auth_cfg_fn())
        renderer.render("manual", no_cache=no_cache)
        transcript = renderer.transcript.read_text(encoding="utf-8") if renderer.transcript.exists() else ""
        return JSONResponse({
            "ok": True,
            "state": renderer.state(),
            "health": renderer.health(),
            "transcript": transcript,
        }, headers=NO_CACHE)

    @router.get("/admin/api/episode.mp3")
    def admin_episode_mp3(request: Request):
        require_session(request, auth_cfg_fn())
        path = renderer.file_to_serve()
        if path is None:
            raise HTTPException(status_code=503, detail="Not ready yet")
        return FileResponse(path, media_type="audio/mpeg", headers=NO_CACHE)

    @router.get("/admin/api/db")
    def admin_db(request: Request):
        require_session(request, auth_cfg_fn())
        return JSONResponse({
            "db_path": str(renderer.store.db_path),
            "tables": renderer.store.dump_tables(),
        }, headers=NO_CACHE)

    return router
