"""Minimal Yoto API client. Standard library only, so tools can run on a bare python3."""

from yoto_common.yoto.auth import YotoAuth
from yoto_common.yoto.content import create_or_update_content, streaming_playlist

__all__ = ["YotoAuth", "create_or_update_content", "streaming_playlist"]
