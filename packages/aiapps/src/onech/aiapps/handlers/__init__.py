"""Hardened AWS Lambda entrypoints for the core `AppStack` API and streaming chat."""

from __future__ import annotations

from onech.aiapps.handlers.api_handler import handler as api_handler
from onech.aiapps.handlers.chat_stream import handler as chat_stream_handler

__all__ = ["api_handler", "chat_stream_handler"]
