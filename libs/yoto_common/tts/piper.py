"""Local TTS with Piper (https://github.com/OHF-Voice/piper1-gpl).

Voices are downloaded on first use from Hugging Face into <work_dir>/voices.
Voice list & samples: https://rhasspy.github.io/piper-samples/
"""

from __future__ import annotations

import logging
import threading
import wave
from pathlib import Path

import httpx

from yoto_common.tts import TTSProvider

log = logging.getLogger(__name__)

HF_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main"
DEFAULT_VOICES = {"ru": "ru_RU-irina-medium", "pl": "pl_PL-gosia-medium"}


def voice_url(voice: str) -> str:
    """'pl_PL-mc_speech-medium' -> base URL (without .onnx suffix)."""
    locale, speaker, quality = voice.split("-")
    family = locale.split("_")[0]
    return f"{HF_BASE}/{family}/{locale}/{speaker}/{quality}/{voice}"


class PiperTTS(TTSProvider):
    name = "piper"

    def __init__(self, options, work_dir):
        super().__init__(options, work_dir)
        self.voices_dir = Path(options.get("voices_dir", work_dir / "voices"))
        self.voices_dir.mkdir(parents=True, exist_ok=True)
        self._loaded = {}
        self._lock = threading.Lock()

    def voice_name(self, lang: str) -> str:
        return {**DEFAULT_VOICES, **(self.options.get("voices") or {})}[lang]

    def voice_id(self, lang: str) -> str:
        return self.voice_name(lang)

    def cache_salt(self) -> str:
        return str(self.options.get("length_scale", ""))

    def warm_up(self, langs: list[str]) -> None:
        for lang in langs:
            self._voice(lang)

    def _ensure_model(self, voice: str) -> Path:
        onnx = self.voices_dir / f"{voice}.onnx"
        cfg = self.voices_dir / f"{voice}.onnx.json"
        if onnx.exists() and cfg.exists():
            return onnx
        base = voice_url(voice)
        for suffix, target in ((".onnx", onnx), (".onnx.json", cfg)):
            log.info("Downloading Piper voice %s%s", voice, suffix)
            tmp = target.with_name(target.name + ".part")
            with httpx.stream("GET", base + suffix, follow_redirects=True, timeout=120) as r:
                r.raise_for_status()
                with open(tmp, "wb") as f:
                    for chunk in r.iter_bytes():
                        f.write(chunk)
            tmp.replace(target)
        return onnx

    def _voice(self, lang: str):
        from piper import PiperVoice  # lazy: other providers don't need piper installed

        name = self.voice_name(lang)
        with self._lock:
            if name not in self._loaded:
                self._loaded[name] = PiperVoice.load(str(self._ensure_model(name)))
            return self._loaded[name]

    def _synthesize(self, text: str, lang: str, out_path: Path) -> None:
        voice = self._voice(lang)
        length_scale = self.options.get("length_scale")
        with wave.open(str(out_path), "wb") as wf:
            if hasattr(voice, "synthesize_wav"):  # piper-tts >= 1.3
                from piper import SynthesisConfig

                cfg = SynthesisConfig(length_scale=float(length_scale)) if length_scale else None
                voice.synthesize_wav(text, wf, syn_config=cfg)
            else:  # older piper-tts
                kwargs = {"length_scale": float(length_scale)} if length_scale else {}
                voice.synthesize(text, wf, **kwargs)
