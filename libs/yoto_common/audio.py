"""Audio assembly: a list of Segments -> one MP3 via ffmpeg.

A Segment is either spoken text (synthesized by a TTSProvider) or a ready
audio file (e.g. a song). Each segment may be followed by a pause.
"""

from __future__ import annotations

import logging
import subprocess
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from yoto_common.tts import TTSProvider

log = logging.getLogger(__name__)
SAMPLE_RATE = 44100


@dataclass
class Segment:
    text: str = ""
    lang: str = "ru"
    pause: float = 0.5  # silence after this segment, seconds
    audio_file: Optional[Path] = None  # play this file instead of TTS
    max_seconds: Optional[float] = None  # trim audio_file (with a fade-out)
    volume: float = 1.0
    block: str = ""  # optional origin block name (e.g. "weather")


def segments_to_text(segments: list[Segment]) -> str:
    """Human-readable transcript, one line per segment."""
    lines = []
    for s in segments:
        if s.audio_file:
            lines.append(f"[music: {s.audio_file.name}]")
        elif s.text:
            lines.append(f"[{s.lang}] {s.text}")
    return "\n".join(lines)


def silence(work_dir: Path, seconds: float) -> Path:
    """Return a cached mono WAV of the given length."""
    path = work_dir / "silence" / f"{int(seconds * 1000)}ms.wav"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(SAMPLE_RATE)
            wf.writeframes(b"\x00\x00" * int(SAMPLE_RATE * seconds))
    return path


def _media_duration(path: Path, max_seconds: Optional[float] = None) -> float:
    """Measure WAV (stdlib) or MP3/audio (ffmpeg) duration in seconds."""
    dur: Optional[float] = None
    if path.suffix.lower() == ".wav":
        try:
            with wave.open(str(path), "rb") as wf:
                rate = wf.getframerate()
                if rate > 0:
                    dur = wf.getnframes() / float(rate)
        except (wave.Error, OSError):
            dur = None
    if dur is None:
        dur = duration_seconds(path) or 0.0
    if max_seconds is not None and dur > max_seconds:
        dur = float(max_seconds)
    return dur


def render_mp3(segments: list[Segment], tts: TTSProvider, out_path: Path, work_dir: Path,
               bitrate: str = "128k", lead_in: float = 0.5,
               timings_out: Optional[list[dict]] = None) -> None:
    """Synthesize and concatenate segments into out_path (written atomically)."""
    inputs: list[Path] = []
    filters: list[str] = []
    labels: list[str] = []

    def add(path: Path, extra: str = "") -> None:
        i = len(inputs)
        inputs.append(path)
        chain = f"aresample={SAMPLE_RATE},aformat=sample_fmts=fltp:channel_layouts=mono"
        if extra:
            chain += "," + extra
        filters.append(f"[{i}:a]{chain}[a{i}]")
        labels.append(f"[a{i}]")

    spoken = [(seg.text, seg.lang) for seg in segments if not seg.audio_file and seg.text.strip()]
    wavs = tts.synthesize_many(spoken)

    cursor = 0.0
    if lead_in > 0:
        add(silence(work_dir, lead_in))
        cursor += lead_in
    for seg in segments:
        if seg.audio_file:
            extra = []
            if seg.max_seconds:
                fade_at = max(seg.max_seconds - 3, 0)
                extra.append(f"atrim=0:{seg.max_seconds},afade=t=out:st={fade_at}:d=3")
            if seg.volume != 1.0:
                extra.append(f"volume={seg.volume}")
            add(seg.audio_file, ",".join(extra))
            seg_dur = _media_duration(seg.audio_file, seg.max_seconds) if timings_out is not None else 0.0
        elif seg.text.strip():
            wav_path = wavs[(seg.text, seg.lang)]
            add(wav_path)
            seg_dur = _media_duration(wav_path) if timings_out is not None else 0.0
        else:
            continue
        start_t = cursor
        cursor += seg_dur
        if seg.pause > 0:
            add(silence(work_dir, seg.pause))
            cursor += seg.pause
        if timings_out is not None and seg.block:
            if timings_out and timings_out[-1]["block"] == seg.block:
                timings_out[-1]["end"] = round(cursor, 2)
            else:
                timings_out.append({"block": seg.block, "start": round(start_t, 2), "end": round(cursor, 2)})
    if not inputs:
        raise ValueError("Nothing to render")

    filter_complex = ";".join(filters) + ";" + "".join(labels) + f"concat=n={len(labels)}:v=0:a=1[out]"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(out_path.stem + ".tmp.mp3")
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    for p in inputs:
        cmd += ["-i", str(p)]
    cmd += ["-filter_complex", filter_complex, "-map", "[out]",
            "-c:a", "libmp3lame", "-b:a", bitrate, "-ar", str(SAMPLE_RATE), str(tmp)]
    log.info("Assembling MP3 (%d parts) -> %s", len(labels), out_path.name)
    started = time.monotonic()
    subprocess.run(cmd, check=True)
    tmp.replace(out_path)
    log.info("MP3 assembled in %.1fs (%d KB): %s",
             time.monotonic() - started, out_path.stat().st_size // 1024, out_path.name)


def duration_seconds(path: Path) -> Optional[float]:
    """Best-effort MP3 duration via ffprobe/ffmpeg; None if unavailable."""
    try:
        out = subprocess.run(["ffmpeg", "-i", str(path)], capture_output=True, text=True).stderr
    except FileNotFoundError:
        return None
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("Duration:"):
            h, m, s = line.split(",")[0].split()[1].split(":")
            return int(h) * 3600 + int(m) * 60 + float(s)
    return None
