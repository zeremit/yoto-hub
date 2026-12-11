#!/usr/bin/env python3
"""Create (or update) a Yoto "Make Your Own" playlist that streams from a yoto-hub app.

Runs on a bare macOS python3 (standard library only).

1. Register an app at https://yoto.dev, copy its Client ID and allow the
   redirect URL http://127.0.0.1:8787/callback.
2. Run, e.g. for the morning app:
     python3 tools/yoto_card.py --client-id XXX --app morning \
         --url https://yoto.example.com/morning/<SECRET_TOKEN>/episode.mp3
3. In the Yoto app: Library -> the new playlist -> link it to a blank MYO card.

Re-run with --card-id <id> to update the same playlist.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "libs" / "yoto_common" / "src"))

from yoto_common.yoto import YotoAuth, create_or_update_content, streaming_playlist  # noqa: E402

APP_PRESETS = {
    "morning": {
        "title": "Доброе утро",
        "description": "Morning show: weather, today's plan, Polish word of the day, a riddle.",
    },
}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--client-id", required=True)
    p.add_argument("--url", required=True, help="Public HTTPS URL of the stream")
    p.add_argument("--app", choices=sorted(APP_PRESETS), help="Use title/description preset of an app")
    p.add_argument("--title")
    p.add_argument("--description", default="")
    p.add_argument("--card-id", help="Update an existing playlist instead of creating a new one")
    p.add_argument("--dry-run", action="store_true", help="Only print the JSON payload")
    args = p.parse_args()

    preset = APP_PRESETS.get(args.app or "", {})
    title = args.title or preset.get("title") or "Yoto Hub"
    description = args.description or preset.get("description", "")
    payload = streaming_playlist(title, args.url, description, args.card_id)
    if args.dry_run:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    auth = YotoAuth(args.client_id, ROOT / ".yoto_tokens.json")
    try:
        card = create_or_update_content(payload, auth.access_token())
    except RuntimeError as e:
        sys.exit(str(e))
    print("Done! cardId:", card.get("cardId"))
    print("Now link this playlist to a blank MYO card in the Yoto app.")


if __name__ == "__main__":
    main()
