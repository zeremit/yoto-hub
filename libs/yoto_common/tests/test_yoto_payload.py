import urllib.parse

from yoto_common.yoto.auth import YotoAuth, pkce_pair
from yoto_common.yoto.content import streaming_playlist


def test_streaming_playlist_payload():
    p = streaming_playlist("Доброе утро", "https://x.test/morning/T/episode.mp3", "desc")
    track = p["content"]["chapters"][0]["tracks"][0]
    assert track["type"] == "stream"
    assert track["format"] == "mp3"
    assert track["trackUrl"] == "https://x.test/morning/T/episode.mp3"
    assert "cardId" not in p


def test_streaming_playlist_update_has_card_id():
    assert streaming_playlist("t", "https://u", card_id="abc")["cardId"] == "abc"


def test_pkce_pair_is_s256():
    import base64
    import hashlib

    verifier, challenge = pkce_pair()
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert challenge == expected


def test_authorize_url_contains_required_params(tmp_path):
    auth = YotoAuth("cid", tmp_path / "t.json")
    q = urllib.parse.parse_qs(urllib.parse.urlparse(auth.authorize_url("ch", "st")).query)
    assert q["client_id"] == ["cid"]
    assert q["code_challenge_method"] == ["S256"]
    assert "user:content:manage" in q["scope"][0]
    assert "offline_access" in q["scope"][0]
    assert q["audience"] == ["https://api.yotoplay.com"]
