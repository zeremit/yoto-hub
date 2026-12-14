"""Renderer service: owns the output files and the background scheduling loop."""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from digest.blocks.schedule import (
    active_schedule_key,
    items_for_date,
    next_event_at,
    split_by_time,
)
from digest.config import load_config
from digest.daypart import DaypartCfg, daypart_of, target_date_of
from digest.episode import build_episode, fallback_segments, tz_of
from digest.scheduler import (
    RenderCfg,
    RenderMeta,
    active_config_digest,
    choose_file,
    next_render_at,
    render_due,
)
from digest.store import ConfigStore
from yoto_common import prune_old_files
from yoto_common.audio import duration_seconds, render_mp3, segments_to_text
from yoto_common.metrics import RENDER_DURATION, RENDER_IN_PROGRESS, RENDER_TOTAL, dir_stats
from yoto_common.tts import TTSProvider, create_provider

log = logging.getLogger(__name__)

TICK_SECONDS = 30


@dataclass
class Settings:
    config_path: Path
    data_dir: Path
    token: str
    metrics_port: int = 0

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            config_path=Path(os.environ.get("CONFIG_PATH", "/config/config.yaml")),
            data_dir=Path(os.environ.get("DATA_DIR", "/data")),
            token=os.environ.get("SECRET_TOKEN", ""),
            metrics_port=int(os.environ.get("METRICS_PORT") or 0),
        )


class Renderer:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.store = ConfigStore(settings.config_path, settings.data_dir / "digest.db")
        self.out_dir = settings.data_dir / "out"
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.episode = self.out_dir / "episode.mp3"
        self.transcript = self.out_dir / "episode.txt"
        self.meta_path = self.out_dir / "meta.json"
        self.state_path = self.out_dir / "state.json"
        self.fallback = self.out_dir / "fallback.mp3"
        self.fallback_txt = self.out_dir / "fallback.txt"
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.rendering = False
        self.last_error: Optional[str] = None
        self.last_error_at: Optional[str] = None
        self._tts: Optional[TTSProvider] = None
        self._tts_key: Optional[str] = None
        self._last_pruned_date: Optional[dt.date] = None

    # --- config & helpers -------------------------------------------------
    def config(self) -> dict[str, Any]:
        return self.store.load()  # re-read YAML + SQLite overrides without restart

    def config_mtime(self) -> float:
        return self.store.yaml_mtime()

    def config_version(self) -> tuple[float, int]:
        return self.store.version()

    def now(self, config: dict[str, Any]) -> dt.datetime:
        return dt.datetime.now(tz_of(config))

    def meta(self) -> Optional[RenderMeta]:
        return RenderMeta.load(self.meta_path)

    def tts(self, config: dict[str, Any]) -> TTSProvider:
        key = repr(config.get("tts", {}))
        if self._tts is None or key != self._tts_key:
            self._tts = create_provider(config.get("tts", {}), self.settings.data_dir, app_name="digest")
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

    def render(self, reason: str = "manual", *, no_cache: bool = False) -> RenderMeta:
        """Render the digest for the current moment. Blocks if another render is running."""
        with self.lock:
            self.rendering = True
            RENDER_IN_PROGRESS.labels("digest").set(1)
            started = time.monotonic()
            try:
                mtime, db_ver = self.config_version()
                config = self.config()
                self.ensure_fallback(config)
                now = self.now(config)
                dp = daypart_of(now, DaypartCfg.from_config(config))
                skey = active_schedule_key(config, now)
                cfg_digest = active_config_digest(config, now)
                log.info("Render started (%s/%s%s)", dp, reason, ", no-cache" if no_cache else "")
                segments, extra = build_episode(config, now, work_dir=self.settings.data_dir, no_cache=no_cache)
                tts_provider = self.tts(config)
                bitrate = (config.get("audio") or {}).get("bitrate", "128k")
                timings: list[dict[str, Any]] = []
                render_mp3(segments, tts_provider, self.episode, self.settings.data_dir, bitrate,
                           timings_out=timings)
                self.transcript.write_text(segments_to_text(segments), encoding="utf-8")
                extra["tts"] = {
                    "provider": tts_provider.name,
                    "voices": {"ru": tts_provider.voice_id("ru"), "pl": tts_provider.voice_id("pl")},
                }
                self._save_state(extra)
                meta = RenderMeta(
                    rendered_at=now.isoformat(timespec="seconds"),
                    render_seconds=round(time.monotonic() - started, 2),
                    config_mtime=mtime,
                    config_version=db_ver,
                    config_digest=cfg_digest,
                    reason=reason,
                    duration_seconds=duration_seconds(self.episode),
                    daypart=dp,
                    schedule_key=skey,
                    block_offsets=timings,
                )
                meta.save(self.meta_path)
                if self._last_pruned_date != now.date():
                    self.prune_cache(config)
                    self._last_pruned_date = now.date()
                self.last_error = None
                self.last_error_at = None
                RENDER_DURATION.labels("digest").observe(time.monotonic() - started)
                RENDER_TOTAL.labels("digest", reason, "ok").inc()
                log.info("Episode rendered (%s/%s) in %.1fs (%.1fs audio)",
                         dp, reason, meta.render_seconds, meta.duration_seconds or 0.0)
                return meta
            except Exception as e:
                RENDER_TOTAL.labels("digest", reason, "error").inc()
                self.last_error = f"{type(e).__name__}: {e}"
                try:
                    self.last_error_at = self.now(self.config()).isoformat(timespec="seconds")
                except Exception:
                    self.last_error_at = dt.datetime.now().isoformat(timespec="seconds")
                raise
            finally:
                self.rendering = False
                RENDER_IN_PROGRESS.labels("digest").set(0)

    def prune_cache(self, config: Optional[dict[str, Any]] = None) -> int:
        """Delete tts-cache / text-cache files unused for `render.cache_days` days."""
        days = RenderCfg.from_config(config if config is not None else self.config()).cache_days
        removed = prune_old_files(self.settings.data_dir / "tts-cache", days, suffixes=(".wav",))
        removed += prune_old_files(self.settings.data_dir / "text-cache", days, suffixes=(".json",))
        if removed:
            log.info("Pruned %d cached file(s) older than %d days", removed, days)
        return removed

    def _save_state(self, extra: dict[str, Any]) -> None:
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(extra, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.state_path)

    def render_if_due(self) -> Optional[str]:
        config = self.config()
        now = self.now(config)
        dp = daypart_of(now, DaypartCfg.from_config(config))
        skey = active_schedule_key(config, now)
        mtime, db_ver = self.config_version()
        cfg_digest = active_config_digest(config, now)
        reason = render_due(
            now, self.meta(), mtime,
            RenderCfg.from_config(config), self.episode.exists(),
            daypart=dp, schedule_key=skey, config_version=db_ver, config_digest=cfg_digest,
        )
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
        wait_seconds = TICK_SECONDS
        while True:
            try:
                self.render_if_due()
                wait_seconds = TICK_SECONDS
            except Exception:
                log.exception("Background render failed (retry in %ds)", wait_seconds)
                wait_seconds = min(wait_seconds * 2, 300)
            self.wake.wait(wait_seconds)
            if self.wake.is_set():
                wait_seconds = TICK_SECONDS
            self.wake.clear()

    def start(self) -> threading.Thread:
        t = threading.Thread(target=self.loop, name="renderer", daemon=True)
        t.start()
        return t

    # --- serving ----------------------------------------------------------
    def file_to_serve_with_kind(self) -> tuple[Optional[Path], str]:
        """Never renders. Returns `(path, "episode"|"fallback"|"none")` and kicks if stale."""
        config = self.config()
        now = self.now(config)
        meta = self.meta()
        dp = daypart_of(now, DaypartCfg.from_config(config))
        skey = active_schedule_key(config, now)
        if (meta is None or meta.date != now.date() or not self.episode.exists()
                or (meta.daypart and meta.daypart != dp)
                or (meta.schedule_key and meta.schedule_key != skey)):
            self.kick()
        choice = choose_file(now.date(), meta, RenderCfg.from_config(config),
                             self.episode.exists(), self.fallback.exists())
        path = {"episode": self.episode, "fallback": self.fallback}.get(choice or "")
        return path, (choice or "none")

    def file_to_serve(self) -> Optional[Path]:
        """Never renders. Kicks a background render if the episode is stale or daypart changed."""
        return self.file_to_serve_with_kind()[0]

    def metrics_snapshot(self) -> dict[str, Any]:
        """Return live episode freshness & cache disk metrics for Prometheus scrapes."""
        config = self.config()
        now = self.now(config)
        meta = self.meta()
        dp = daypart_of(now, DaypartCfg.from_config(config))
        skey = active_schedule_key(config, now)
        return {
            "fresh": self._is_fresh(meta, now, dp, skey),
            "has_error": self.last_error is not None,
            "rendered_at": meta.rendered_at if meta else None,
            "duration_seconds": meta.duration_seconds if meta else None,
            "caches": {
                "tts": dir_stats(self.settings.data_dir / "tts-cache", (".wav",)),
                "text": dir_stats(self.settings.data_dir / "text-cache", (".json",)),
            },
        }

    def _is_fresh(self, meta: Optional[RenderMeta], now: dt.datetime, dp: str, skey: str) -> bool:
        return bool(
            meta and meta.date == now.date() and self.episode.exists()
            and (not meta.daypart or meta.daypart == dp)
            and (not meta.schedule_key or meta.schedule_key == skey)
        )

    def state(self) -> dict[str, Any]:
        config = self.config()
        now = self.now(config)
        dcfg = DaypartCfg.from_config(config)
        dp = daypart_of(now, dcfg)
        target = target_date_of(now, dcfg)
        today_items = items_for_date(config, now.date())
        completed, remaining = split_by_time(today_items, now.time())
        cached_extra: dict[str, Any] = {}
        try:
            cached_extra = json.loads(self.state_path.read_text("utf-8"))
        except (FileNotFoundError, ValueError):
            pass
        meta = self.meta()
        cfg = RenderCfg.from_config(config)
        skey = active_schedule_key(config, now)
        serving = choose_file(now.date(), meta, cfg, self.episode.exists(), self.fallback.exists())
        last_render = None
        if meta is not None:
            last_render = {
                "rendered_at": meta.rendered_at,
                "render_seconds": meta.render_seconds,
                "reason": meta.reason,
                "daypart": meta.daypart or None,
                "duration_seconds": meta.duration_seconds,
                "fresh": self._is_fresh(meta, now, dp, skey),
                "block_offsets": meta.block_offsets,
                "writer": cached_extra.get("writer"),
                "tts": cached_extra.get("tts"),
            }
        sched = {
            "mode": "tomorrow" if dp == "night" else "today",
            "completed": completed,
            "remaining": remaining,
        }
        if dp == "night":
            sched["tomorrow"] = items_for_date(config, target)
        return {
            "now": now.isoformat(timespec="seconds"),
            "daypart": dp,
            "target_date": target.isoformat(),
            "serving": serving,
            "last_render": last_render,
            "last_error": self.last_error,
            "last_error_at": self.last_error_at,
            "weather": cached_extra.get("weather"),
            "schedule": sched,
        }

    def health(self) -> dict[str, Any]:
        config = self.config()
        now = self.now(config)
        meta = self.meta()
        cfg = RenderCfg.from_config(config)
        dcfg = DaypartCfg.from_config(config)
        dp = daypart_of(now, dcfg)
        skey = active_schedule_key(config, now)
        nxt = next_render_at(now, meta, cfg, dcfg=dcfg, next_event=next_event_at(config, now))
        fresh = self._is_fresh(meta, now, dp, skey)
        return {
            "ok": self.last_error is None,
            "rendering": self.rendering,
            "daypart": dp,
            "rendered_at": meta.rendered_at if meta else None,
            "render_seconds": meta.render_seconds if meta else None,
            "reason": meta.reason if meta else None,
            "duration_seconds": meta.duration_seconds if meta else None,
            "age_minutes": round((now - meta.rendered_dt).total_seconds() / 60, 1) if meta else None,
            "fresh": fresh,
            "next_render": nxt.isoformat(timespec="minutes"),
            "fallback_ready": self.fallback.exists(),
            "last_error": self.last_error,
            "last_error_at": self.last_error_at,
        }
