"""Play a song from a folder on the NAS (mounted into the container)."""

from __future__ import annotations

from pathlib import Path

from morning.blocks import block
from morning.core import Context, Segment

AUDIO_EXT = {".mp3", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".wav"}


@block("music")
def music(ctx: Context, opts: dict) -> list[Segment]:
    cfg = {**(ctx.config.get("music") or {}), **opts}
    if ctx.daypart == "night" and not cfg.get("play_at_night", False):
        return []
    folder = Path(cfg.get("dir", "/music"))
    if not folder.is_dir():
        return []
    files = sorted(p for p in folder.rglob("*") if p.suffix.lower() in AUDIO_EXT)
    if not files:
        return []
    song = ctx.rng.choice(files)
    segs = []
    if cfg.get("announce", True):
        segs.append(Segment(ctx.pick(["А теперь — песенка!", "Включаю музыку!"]), pause=0.4))
    segs.append(Segment(
        audio_file=song,
        max_seconds=float(cfg["max_seconds"]) if cfg.get("max_seconds") else None,
        volume=float(cfg.get("volume", 0.8)),
        pause=0.5,
    ))
    return segs
