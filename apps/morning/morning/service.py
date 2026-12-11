"""Renderer service: owns the output files and the background scheduling loop."""

from __future__ import annotations

import datetime as dt
import logging
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from morning.config import load_config
from morning.episode import build_segments, fallback_segments, tz_of
from morning.scheduler import RenderCfg, RenderMeta, choose_file, next_render_at, render_due
from yoto_common.audio import duration_seconds, render_mp3, segments_to_text
from yoto_common.tts import TTSProvider, create_provider

log = logging.getLogger(__name__)

TICK_SECONDS = 30


@dataclass
class Settings:
    config_path: Path
    data_dir: Path
    token: str

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            config_path=Path(os.environ.get("CONFIG_PATH", "/config/config.yaml")),
            data_dir=Path(os.environ.get("DATA_DIR", "/data")),
            token=os.environ.get("SECRET_TOKEN", ""),
        )


class Renderer:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.out_dir = settings.data_dir / "out"
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.episode = self.out_dir / "episode.mp3"
        self.transcript = self.out_dir / "episode.txt"
        self.meta_path = self.out_dir / "meta.json"
        self.fallback = self.out_dir / "fallback.mp3"
        self.fallback_txt = self.out_dir / "fallback.txt"
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.rendering = False
        self.last_error: Optional[str] = None
        self._tts: Optional[TTSProvider] = None
        self._tts_key: Optional[str] = None

    # --- config & helpers -------------------------------------------------
    def config(self) -> dict[str, Any]:
        return load_config(self.settings.config_path)  # re-read: edits apply without restart

    def config_mtime(self) -> float:
        try:
            return self.settings.config_path.stat().st_mtime
        except FileNotFoundError:
            return 0.0

    def now(self, config: dict[str, Any]) -> dt.datetime:
        return dt.datetime.now(tz_of(config))

    def meta(self) -> Optional[RenderMeta]:
        return RenderMeta.load(self.meta_path)

    def tts(self, config: dict[str, Any]) -> TTSProvider:
        key = repr(config.get("tts", {}))
        if self._tts is None or key != self._tts_key:
            self._tts = create_provider(config.get("tts", {}), self.settings.data_dir)
            self._tts_key = key
        return self._tts

    # --- rendering --------------------------------------------------------
    def ensure_fallback(self, config: dict[str, Any]) -> None:
        segments = fallback_segments(config)
        text = segments_to_text(segments)
        if self.fallback.exists() and self.fallback_txt.exists() and self.fallback_txt.read_text("utf-8") == text:
            return
        render_mp3(segments, self.tts(config), self.fallback, self.settings.data_dir)
        self.fallback_txt.write_text(text, encoding="utf-8")
        log.info("Fallback rendered")

    def render(self, reason: str = "manual") -> RenderMeta:
        """Render today's episode. Blocks if another render is running."""
        with self.lock:
            self.rendering = True
            try:
                started = time.monotonic()
                mtime = self.config_mtime()
                config = self.config()
                self.ensure_fallback(config)
                now = self.now(config)
                segments = build_segments(config, now, work_dir=self.settings.data_dir)
                bitrate = (config.get("audio") or {}).get("bitrate", "128k")
                render_mp3(segments, self.tts(config), self.episode, self.settings.data_dir, bitrate)
                self.transcript.write_text(segments_to_text(segments), encoding="utf-8")
                meta = RenderMeta(
                    rendered_at=now.isoformat(timespec="seconds"),
                    render_seconds=round(time.monotonic() - started, 2),
                    config_mtime=mtime,
                    reason=reason,
                    duration_seconds=duration_seconds(self.episode),
                )
                meta.save(self.meta_path)
                self.last_error = None
                log.info("Episode rendered (%s) in %.1fs", reason, meta.render_seconds)
                return meta
            except Exception as e:
                self.last_error = f"{type(e).__name__}: {e}"
                raise
            finally:
                self.rendering = False

    def render_if_due(self) -> Optional[str]:
        config = self.config()
        reason = render_due(self.now(config), self.meta(), self.config_mtime(),
                            RenderCfg.from_config(config), self.episode.exists())
        if reason and not self.lock.locked():
            self.render(reason)
        return reason

    def kick(self) -> None:
        """Ask the background loop to check right away."""
        self.wake.set()

    def warm_up(self) -> None:
        config = self.config()
        try:
            self.tts(config).warm_up(["ru", "pl"])
            self.ensure_fallback(config)
        except Exception:
            log.exception("Warm-up failed")

    def loop(self) -> None:
        self.warm_up()
        while True:
            try:
                self.render_if_due()
            except Exception:
                log.exception("Background render failed")
            self.wake.wait(TICK_SECONDS)
            self.wake.clear()

    def start(self) -> threading.Thread:
        t = threading.Thread(target=self.loop, name="renderer", daemon=True)
        t.start()
        return t

    # --- serving ----------------------------------------------------------
    def file_to_serve(self) -> Optional[Path]:
        """Never renders. Kicks a background render if the episode is stale."""
        config = self.config()
        meta = self.meta()
        today = self.now(config).date()
        if meta is None or meta.date != today or not self.episode.exists():
            self.kick()
        choice = choose_file(today, meta, RenderCfg.from_config(config),
                             self.episode.exists(), self.fallback.exists())
        return {"episode": self.episode, "fallback": self.fallback}.get(choice or "")

    def health(self) -> dict[str, Any]:
        config = self.config()
        now = self.now(config)
        meta = self.meta()
        cfg = RenderCfg.from_config(config)
        return {
            "ok": self.last_error is None,
            "rendering": self.rendering,
            "rendered_at": meta.rendered_at if meta else None,
            "render_seconds": meta.render_seconds if meta else None,
            "reason": meta.reason if meta else None,
            "duration_seconds": meta.duration_seconds if meta else None,
            "age_minutes": round((now - meta.rendered_dt).total_seconds() / 60, 1) if meta else None,
            "fresh": bool(meta and meta.date == now.date() and self.episode.exists()),
            "next_render": next_render_at(now, meta, cfg).isoformat(timespec="minutes"),
            "fallback_ready": self.fallback.exists(),
            "last_error": self.last_error,
        }
