"""CLI for local testing without the server.

  python -m morning.cli --config config.example.yaml --text
  python -m morning.cli --config config.example.yaml --text --date 2026-12-14 --time 20:30
  python -m morning.cli --config config.example.yaml --out /tmp/episode.mp3
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
from pathlib import Path

from morning.config import load_config
from morning.daypart import parse_hhmm
from morning.episode import build_segments, tz_of
from yoto_common.audio import render_mp3, segments_to_text
from yoto_common.tts import create_provider


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--date", help="Pretend date is YYYY-MM-DD")
    p.add_argument("--time", help="Pretend local time is HH:MM")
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
        now = now.replace(year=d.year, month=d.month, day=d.day)
    if args.time:
        t = parse_hhmm(args.time)
        now = now.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
    elif args.date:
        now = now.replace(hour=7, minute=30, second=0, microsecond=0)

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
