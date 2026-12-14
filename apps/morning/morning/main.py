"""HTTP API of the morning app.

Behind the gateway these are served under /morning, e.g.
https://yoto.example.com/morning/<SECRET_TOKEN>/episode.mp3
"""

from __future__ import annotations

import logging
import os
import secrets
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse

from morning.admin import create_admin_router
from morning.service import Renderer, Settings
from yoto_common.web_auth import AdminAuthConfig, create_auth_router

NO_CACHE = {"Cache-Control": "no-store, max-age=0"}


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
        if start_background:
            renderer.start()
        yield

    app = FastAPI(title="yoto-hub: morning", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.renderer = renderer
    app.include_router(create_auth_router(cfg_fn))
    app.include_router(create_admin_router(renderer, cfg_fn))

    def check(token: str) -> None:
        if not secrets.compare_digest(token.encode(), settings.token.encode()):
            raise HTTPException(status_code=404)

    @app.get("/health")
    def health() -> dict:
        return renderer.health()

    @app.api_route("/{token}/episode.mp3", methods=["GET", "HEAD"])
    def episode_mp3(token: str):
        check(token)
        path = renderer.file_to_serve()  # never renders synchronously
        if path is None:
            raise HTTPException(status_code=503, detail="Not ready yet", headers={"Retry-After": "60"})
        return FileResponse(path, media_type="audio/mpeg", headers=NO_CACHE)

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
    """Entry point for uvicorn: `uvicorn morning.main:app_factory --factory`."""
    _setup_logging()
    return create_app()
