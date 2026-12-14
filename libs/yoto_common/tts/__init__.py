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
import os
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from yoto_common import import_object

BUILTIN = {
    "piper": "yoto_common.tts.piper:PiperTTS",
    "google": "yoto_common.tts.google:GoogleTTS",
}


class TTSProvider(ABC):
    """Writes a WAV file for (text, lang). Results are cached on disk by content."""

    name = "base"

    def __init__(self, options: dict[str, Any], work_dir: Path):
        self.options = options
        self.work_dir = work_dir
        self.cache_dir = work_dir / "tts-cache" / self.name
        self.cache_dir.mkdir(parents=True, exist_ok=True)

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
            tmp = out.with_suffix(".tmp.wav")
            self._synthesize(text, lang, tmp)
            tmp.replace(out)
        else:
            os.utime(out, None)
        return out

    def warm_up(self, langs: list[str]) -> None:
        """Optional: load models ahead of time."""

    @abstractmethod
    def _synthesize(self, text: str, lang: str, out_path: Path) -> None: ...


def create_provider(tts_config: dict[str, Any], work_dir: Path) -> TTSProvider:
    provider = tts_config.get("provider", "piper")
    cls = import_object(BUILTIN.get(provider, provider))
    options = tts_config.get(provider, {}) if provider in BUILTIN else tts_config.get("options", {})
    return cls(options or {}, work_dir)
