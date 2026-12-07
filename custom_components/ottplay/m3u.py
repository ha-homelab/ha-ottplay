"""Bounded M3U/M3U8 playlist parsing for a Home Assistant channel source.

The parser is deliberately conservative: it reads the extended ``#EXTINF``
attributes and the playable URI only, never opens a stream, and returns a
frozen record per entry. Anything malformed is skipped rather than raising, so
one bad line in a large list cannot make the whole source unusable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

MAX_PLAYLIST_BYTES = 8 * 1024 * 1024
MAX_CHANNELS = 20_000
MAX_LINE_CHARS = 4096
MAX_NAME_CHARS = 256
MAX_GROUP_CHARS = 128
MAX_URL_CHARS = 2048

_EXTINF = re.compile(r"^#EXTINF:\s*(-?\d+(?:\.\d+)?)\s*(.*)$", re.IGNORECASE)
_ATTRIBUTE = re.compile(r'([A-Za-z0-9_-]+)="([^"]*)"|([A-Za-z0-9_-]+)=([^\s"]+)')
_SCHEMES = ("http", "https")


@dataclass(frozen=True, slots=True)
class Channel:
    """One playable channel from a playlist."""

    name: str
    url: str
    tvg_id: str = ""
    tvg_name: str = ""
    group: str = ""
    logo: str = ""
    number: int = 0


class PlaylistError(ValueError):
    """The playlist cannot be parsed within the integration's bounds."""


def _attributes(raw: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for match in _ATTRIBUTE.finditer(raw):
        key = match.group(1) or match.group(3)
        value = match.group(2) if match.group(1) else match.group(4)
        if key is None or value is None:
            continue
        result[key.lower()] = value
    return result


def _playable(url: str) -> bool:
    """Only absolute HTTP(S) URLs are played; relative and scheme tricks are refused."""
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    return (
        parsed.scheme.lower() in _SCHEMES
        and bool(parsed.hostname)
        and parsed.username is None
        and parsed.password is None
    )


def parse(text: str) -> list[Channel]:
    """Parse an M3U playlist into bounded channel records.

    Invalid entries are skipped. The function raises only when the document
    itself exceeds the size or channel-count limit.
    """
    if not isinstance(text, str):
        raise PlaylistError("Playlist must be text")
    if len(text.encode("utf-8", "replace")) > MAX_PLAYLIST_BYTES:
        raise PlaylistError("Playlist is too large")
    channels: list[Channel] = []
    pending: dict[str, str] | None = None
    pending_duration = 0

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if len(line) > MAX_LINE_CHARS:
            pending = None
            continue
        if line.startswith("#"):
            match = _EXTINF.match(line)
            if match is not None:
                try:
                    pending_duration = int(float(match.group(1)))
                except TypeError, ValueError:
                    pending_duration = 0
                rest = match.group(2)
                comma = rest.find(",")
                title = rest[comma + 1 :].strip() if comma >= 0 else ""
                attributes = _attributes(rest[:comma] if comma >= 0 else rest)
                pending = {
                    **attributes,
                    "title": title[:MAX_NAME_CHARS],
                    "duration": str(pending_duration),
                }
            continue
        if not _playable(line) or len(line) > MAX_URL_CHARS:
            pending = None
            continue
        if len(channels) >= MAX_CHANNELS:
            raise PlaylistError("Playlist has too many channels")
        attributes = pending or {"title": "", "duration": "0"}
        name = attributes.get("title") or attributes.get("tvg-name") or ""
        name = name.strip()[:MAX_NAME_CHARS]
        if not name:
            pending = None
            continue
        channels.append(
            Channel(
                name=name,
                url=line,
                tvg_id=attributes.get("tvg-id", "")[:MAX_NAME_CHARS],
                tvg_name=attributes.get("tvg-name", "")[:MAX_NAME_CHARS],
                group=attributes.get("group-title", "")[:MAX_GROUP_CHARS],
                logo=attributes.get("tvg-logo", "")[:MAX_URL_CHARS],
                number=len(channels) + 1,
            )
        )
        pending = None

    if not channels:
        raise PlaylistError("Playlist has no playable channels")
    return channels
