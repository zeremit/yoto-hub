"""Pluggable text-to-speech.

Built-in providers: "piper" (local, default) and "google" (Cloud TTS).
Custom provider: `provider: "my_module:MyTTS"` — a TTSProvider subclass.

Config shape (any app):

    tts:
      provider: piper
      piper:   {voices: {ru: ..., pl: ...}, length_scale: 1.1}
      google:  {api_key: ..., voices: {...}, speaking_rate: 0.95}
      options: {...}            # options for a custom provider
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from yoto_common import import_object

log = logging.getLogger(__name__)

BUILTIN = {
    "piper": "yoto_common.tts.piper:PiperTTS",
    "google": "yoto_common.tts.google:GoogleTTS",
}


class TTSProvider(ABC):
    """Writes a WAV file for (text, lang). Results are cached on disk by content."""

    name = "base"
    default_concurrency = 1

    def __init__(self, options: dict[str, Any], work_dir: Path):
        self.options = options
        self.work_dir = work_dir
        self.cache_dir = work_dir / "tts-cache" / self.name
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.metrics_app: str = ""

    def concurrency(self) -> int:
        raw = self.options.get("concurrency", self.default_concurrency)
        return max(1, int(raw))

    def voice_id(self, lang: str) -> str:
        """Part of the cache key: whatever defines how the voice sounds."""
        return json.dumps(self.options.get("voices", {}).get(lang, lang))

    def cache_salt(self) -> str:
        """Extra cache-key material (speed, pitch, ...)."""
        return ""

    def cache_key(self, text: str, lang: str) -> str:
        raw = json.dumps([self.name, self.voice_id(lang), lang, text, self.cache_salt()])
        return hashlib.sha256(raw.encode()).hexdigest()[:32]

    def synthesize(self, text: str, lang: str) -> Path:
        out = self.cache_dir / f"{self.cache_key(text, lang)}.wav"
        if not out.exists():
            tmp = out.with_name(f"{out.stem}.{os.getpid()}.{threading.get_ident()}.tmp.wav")
            started = time.monotonic()
            try:
                self._synthesize(text, lang, tmp)
                tmp.replace(out)
            except Exception:
                self._record_metric(lang, "error", 0)
                raise
            finally:
                tmp.unlink(missing_ok=True)
            self._record_metric(lang, "synthesized", len(text))
            preview = " ".join(text.split())
            if len(preview) > 60:
                preview = preview[:57] + "..."
            log.info("TTS synthesized [%s] in %.2fs (%d KB): %s",
                     lang, time.monotonic() - started, out.stat().st_size // 1024, preview)
        else:
            os.utime(out, None)
            self._record_metric(lang, "cache", 0)
        return out

    def _record_metric(self, lang: str, outcome: str, chars: int) -> None:
        if not self.metrics_app:
            return
        from yoto_common.metrics import TTS_CHARS, TTS_SEGMENTS

        TTS_SEGMENTS.labels(self.metrics_app, self.name, lang, outcome).inc()
        if chars > 0:
            TTS_CHARS.labels(self.metrics_app, self.name, lang).inc(chars)

    def synthesize_many(self, items: list[tuple[str, str]]) -> dict[tuple[str, str], Path]:
        """Synthesize unique `(text, lang)` pairs using up to `concurrency()` queued workers."""
        unique = list(dict.fromkeys(items))
        if not unique:
            return {}
        workers = min(self.concurrency(), len(unique))
        cached = sum(1 for item in unique if (self.cache_dir / f"{self.cache_key(*item)}.wav").exists())
        log.info("TTS (%s): %d segments (%d unique): %d cached, %d to synthesize (workers=%d)",
                 self.name, len(items), len(unique), cached, len(unique) - cached, workers)
        if workers <= 1:
            return {item: self.synthesize(*item) for item in unique}
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix=f"tts-{self.name}") as pool:
            futures = {pool.submit(self.synthesize, *item): item for item in unique}
            out: dict[tuple[str, str], Path] = {}
            try:
                for fut in as_completed(futures):
                    out[futures[fut]] = fut.result()
            except Exception:
                for fut in futures:
                    fut.cancel()
                raise
            return out

    def warm_up(self, langs: list[str]) -> None:
        """Optional: load models ahead of time."""

    @abstractmethod
    def _synthesize(self, text: str, lang: str, out_path: Path) -> None: ...


def create_provider(tts_config: dict[str, Any], work_dir: Path, app_name: str = "") -> TTSProvider:
    provider = tts_config.get("provider", "piper")
    cls = import_object(BUILTIN.get(provider, provider))
    options = tts_config.get(provider, {}) if provider in BUILTIN else tts_config.get("options", {})
    inst = cls(options or {}, work_dir)
    if app_name:
        inst.metrics_app = app_name
    return inst
