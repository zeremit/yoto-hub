"""CLI for local testing without the server.

  python -m morning.cli --config config.example.yaml --text                  # print today's episode
  python -m morning.cli --config config.example.yaml --text --date 2026-12-15
  python -m morning.cli --config config.example.yaml --out /tmp/episode.mp3   # render audio
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
from pathlib import Path

from morning.config import load_config
from morning.episode import build_segments, tz_of
from yoto_common.audio import render_mp3, segments_to_text
from yoto_common.tts import create_provider


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--date", help="Pretend today is YYYY-MM-DD (07:30)")
    p.add_argument("--text", action="store_true", help="Print the episode transcript")
    p.add_argument("--out", help="Render MP3 to this path")
    p.add_argument("--work-dir", default="../../data/morning", help="TTS cache & voices")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    config = load_config(args.config)
    now = dt.datetime.now(tz_of(config))
    if args.date:
        d = dt.date.fromisoformat(args.date)
        now = now.replace(year=d.year, month=d.month, day=d.day, hour=7, minute=30)

    work = Path(args.work_dir)
    segments = build_segments(config, now, work_dir=work)
    if args.text or not args.out:
        print(segments_to_text(segments))
    if args.out:
        work.mkdir(parents=True, exist_ok=True)
        render_mp3(segments, create_provider(config.get("tts", {}), work), Path(args.out), work)
        print(f"Saved {args.out}")


if __name__ == "__main__":
    main()
