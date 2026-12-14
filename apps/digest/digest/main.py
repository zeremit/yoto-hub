"""HTTP API of the digest app.

Behind the gateway these are served under /digest, e.g.
https://yoto.example.com/digest/<SECRET_TOKEN>/episode.mp3
"""

from __future__ import annotations

import logging
import os
import secrets
import time
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, PlainTextResponse

from digest.admin import create_admin_router
from digest.service import Renderer, Settings
from yoto_common.metrics import (
    HTTP_REQUESTS,
    PLAYBACK_LAST_TS,
    PLAYBACK_REQUESTS,
    register_state_provider,
    start_metrics_server,
)
from yoto_common.web_auth import AdminAuthConfig, create_auth_router

NO_CACHE = {"Cache-Control": "no-store, max-age=0"}
EPISODE_CACHE = {"Cache-Control": "no-cache, must-revalidate"}


def create_app(settings: Optional[Settings] = None, start_background: bool = True,
               auth_cfg: Optional[AdminAuthConfig] = None) -> FastAPI:
    settings = settings or Settings.from_env()
    renderer = Renderer(settings)
    cfg_fn = (lambda: auth_cfg) if auth_cfg is not None else (
        lambda: AdminAuthConfig.from_env(fallback_secret=settings.token)
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if len(settings.token) < 16:
            raise RuntimeError("Set SECRET_TOKEN (at least 16 chars), e.g. `openssl rand -hex 16`")
        register_state_provider("digest", renderer.metrics_snapshot)
        metrics_handle = start_metrics_server(settings.metrics_port)
        if metrics_handle is not None:
            app.state.metrics_port = metrics_handle[0].server_address[1]
        if start_background:
            renderer.start()
        try:
            yield
        finally:
            if metrics_handle is not None:
                metrics_handle[0].shutdown()
                metrics_handle[0].server_close()

    app = FastAPI(title="yoto-hub: digest", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.renderer = renderer
    app.state.metrics_port = settings.metrics_port
    app.include_router(create_auth_router(cfg_fn))
    app.include_router(create_admin_router(renderer, cfg_fn))

    @app.middleware("http")
    async def metrics_middleware(request: Request, call_next):
        response = await call_next(request)
        route_obj = request.scope.get("route")
        # Never expose raw SECRET_TOKEN or random 404 paths inside Prometheus labels.
        route_label = getattr(route_obj, "path", "/<unmatched>")
        HTTP_REQUESTS.labels("digest", request.method, route_label, str(response.status_code)).inc()
        playback_file = getattr(request.state, "playback_file", None)
        if playback_file is not None:
            PLAYBACK_REQUESTS.labels("digest", request.method, playback_file, str(response.status_code)).inc()
            if response.status_code < 400:
                PLAYBACK_LAST_TS.labels("digest").set(time.time())
        return response

    def check(token: str) -> None:
        if not secrets.compare_digest(token.encode(), settings.token.encode()):
            raise HTTPException(status_code=404)

    @app.get("/health")
    def health() -> dict:
        return renderer.health()

    @app.api_route("/{token}/episode.mp3", methods=["GET", "HEAD"])
    def episode_mp3(token: str, request: Request):
        check(token)
        path, kind = renderer.file_to_serve_with_kind()  # never renders synchronously
        request.state.playback_file = kind
        if path is None:
            raise HTTPException(status_code=503, detail="Not ready yet", headers={"Retry-After": "60"})
        headers = EPISODE_CACHE if kind == "episode" else NO_CACHE
        return FileResponse(path, media_type="audio/mpeg", headers=headers)

    @app.get("/{token}/episode.txt", response_class=PlainTextResponse)
    def episode_txt(token: str):
        check(token)
        if not renderer.transcript.exists():
            raise HTTPException(status_code=503, detail="Not ready yet")
        return PlainTextResponse(renderer.transcript.read_text(encoding="utf-8"), headers=NO_CACHE)

    @app.get("/{token}/state")
    def state(token: str) -> dict:
        check(token)
        return renderer.state()

    @app.get("/{token}/refresh", response_class=PlainTextResponse)
    def refresh(token: str, no_cache: bool = Query(False, alias="no-cache")):
        """Manual re-render for parents (waits for the render to finish)."""
        check(token)
        renderer.render("manual", no_cache=no_cache)
        return PlainTextResponse(renderer.transcript.read_text(encoding="utf-8"), headers=NO_CACHE)

    return app


def _setup_logging() -> None:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)


def app_factory() -> FastAPI:
    """Entry point for uvicorn: `uvicorn digest.main:app_factory --factory`."""
    _setup_logging()
    return create_app()
