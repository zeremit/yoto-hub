"""Yoto content API: Make-Your-Own playlists with streaming tracks."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Optional

from yoto_common.yoto.auth import API_BASE


def streaming_playlist(title: str, url: str, description: str = "",
                       card_id: Optional[str] = None, fmt: str = "mp3") -> dict:
    """Payload for POST /content: one chapter with one `stream` track.

    The player fetches `trackUrl` itself, at play time, so the URL must be
    public HTTPS and respond fast.
    """
    track = {"key": "01", "title": title, "type": "stream", "format": fmt, "trackUrl": url}
    payload: dict = {
        "title": title,
        "content": {"chapters": [{"key": "01", "title": title, "overlayLabel": "1", "tracks": [track]}]},
        "metadata": {"description": description},
    }
    if card_id:
        payload["cardId"] = card_id
    return payload


def create_or_update_content(payload: dict, access_token: str) -> dict:
    """POST /content. With `cardId` in payload it updates that playlist."""
    req = urllib.request.Request(
        f"{API_BASE}/content",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req) as r:
            resp = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Yoto API error {e.code}: {e.read().decode(errors='replace')}") from e
    return resp.get("card", resp)
