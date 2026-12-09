"""Validated player links shared by the config flow and the sidebar panel.

Two pieces of information are needed to frame an independent player: the player
server's own origin, and a bounded slug that identifies this panel's instance.
Both are pure functions so the config flow can refuse bad input before an entry
is created, and the panel can rebuild the same values after a restart.
"""

from __future__ import annotations

import hashlib
import re
from urllib.parse import urlsplit

from .const import INSTANCE_MAX, INSTANCE_PATTERN

_SLUG_DROP = re.compile(r"[^a-z0-9_-]+")


class LinkError(ValueError):
    """A player link cannot be used as configured."""


def instance_slug(device_id: str) -> str:
    """Derive a stable, bounded embed instance slug from a device ID."""
    base = _SLUG_DROP.sub("-", device_id.lower()).strip("-_") or "player"
    base = base[:INSTANCE_MAX].rstrip("-_") or "player"
    return base if re.fullmatch(INSTANCE_PATTERN, base) else "player"


def unique_slugs(device_ids: list[str]) -> dict[str, str]:
    """Assign one slug per device ID, disambiguating collisions deterministically."""
    result: dict[str, str] = {}
    taken: set[str] = set()
    for device_id in sorted(device_ids):
        slug = instance_slug(device_id)
        if slug in taken:
            digest = hashlib.sha256(device_id.encode()).hexdigest()[:6]
            slug = f"{slug[: INSTANCE_MAX - 7]}-{digest}"
            counter = 2
            while slug in taken:
                suffix = f"-{counter}"
                slug = f"{slug[: INSTANCE_MAX - len(suffix)]}{suffix}"
                counter += 1
        taken.add(slug)
        result[device_id] = slug
    return result


def normalize_embed_url(value: str) -> str:
    """Accept an absolute HTTP(S) player origin without credentials or a query."""
    if not isinstance(value, str):
        raise LinkError("Embed URL must be text")
    candidate = value.strip().rstrip("/")
    if not candidate or len(candidate) > 2048:
        raise LinkError("Embed URL is empty or too long")
    try:
        parsed = urlsplit(candidate)
    except ValueError:
        raise LinkError("Embed URL is invalid") from None
    if parsed.scheme.lower() not in ("http", "https"):
        raise LinkError("Embed URL must use HTTP or HTTPS")
    if not parsed.hostname or parsed.username or parsed.password:
        raise LinkError("Embed URL must be a bare origin")
    if parsed.query or parsed.fragment:
        raise LinkError("Embed URL must not carry a query or fragment")
    return candidate


def parse_embed_urls(value: str) -> dict[str, str]:
    """Parse ``player-id=origin`` pairs separated by commas or newlines."""
    pairs: dict[str, str] = {}
    for chunk in re.split(r"[,\n]", value or ""):
        entry = chunk.strip()
        if not entry:
            continue
        device_id, separator, url = entry.partition("=")
        device_id = device_id.strip()
        if not separator or not device_id:
            raise LinkError("Use 'player-id=https://host:port' per player")
        if device_id in pairs:
            raise LinkError("Duplicate player in embed URLs")
        pairs[device_id] = normalize_embed_url(url)
    return pairs


def format_embed_urls(pairs: dict[str, str]) -> str:
    """Render the sorted, canonical form stored in the config entry."""
    return ", ".join(f"{device_id}={pairs[device_id]}" for device_id in sorted(pairs))


def parse_m3u_source(value: str) -> str:
    """Accept only an absolute HTTP(S) playlist URL; blank disables the fallback."""
    candidate = (value or "").strip()
    if not candidate:
        return ""
    if not re.fullmatch(r"https?://[^\s]{1,2048}", candidate):
        raise LinkError("Playlist source must be an HTTP(S) URL")
    return candidate
