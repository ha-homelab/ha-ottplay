"""Player-owned catalogue reads for Home Assistant.

The Home Assistant integration never guesses a channel list. It asks the player
for the lightweight ``epg_catalog`` snapshot and validates every field before an
entity or panel uses it. Source URLs and credentials are never part of this
payload.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .api import CommandRejected, CommandUnsupported, OttplayClient, ProtocolError

MAX_CHANNELS = 20_000
MAX_CATALOG_CHARS = 128
MAX_NAME_CHARS = 256
MAX_ARCHIVE_HOURS = 144

_ID = re.compile(r"[^\x00-\x1f\x7f]{1,2048}")
_CATALOG = re.compile(r"[^\x00-\x1f\x7f]{1,128}")


@dataclass(frozen=True, slots=True)
class CatalogChannel:
    """One player-owned channel entry."""

    id: str
    number: int
    name: str
    tvg_id: str = ""
    tvg_name: str = ""
    shift: int = 0
    archive_hours: int = 0


@dataclass(frozen=True, slots=True)
class Catalog:
    """A validated ``epg_catalog`` snapshot."""

    revision: str
    channels: tuple[CatalogChannel, ...]
    archive_version: int = 1
    archive_revision: str = ""


def _text(value: Any, limit: int) -> str | None:
    if not isinstance(value, str) or len(value) > limit:
        return None
    return value


def _int(value: Any, minimum: int, maximum: int) -> int | None:
    if type(value) is not int or not minimum <= value <= maximum:
        return None
    return value


def parse(payload: dict[str, Any]) -> Catalog:
    """Validate a raw ``epg_catalog`` result, raising ``ProtocolError`` on drift."""
    if not isinstance(payload, dict):
        raise ProtocolError("Invalid catalogue payload")
    revision = payload.get("catalog")
    if not isinstance(revision, str) or not _CATALOG.fullmatch(revision):
        raise ProtocolError("Invalid catalogue revision")
    rows = payload.get("channels")
    if not isinstance(rows, list) or len(rows) > MAX_CHANNELS:
        raise ProtocolError("Invalid catalogue channels")

    channels: list[CatalogChannel] = []
    seen_ids: set[str] = set()
    seen_numbers: set[int] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ProtocolError("Invalid catalogue channel")
        identifier = row.get("id")
        if not isinstance(identifier, str) or not _ID.fullmatch(identifier):
            raise ProtocolError("Invalid catalogue channel ID")
        number = _int(row.get("number"), 1, MAX_CHANNELS)
        name = _text(row.get("name"), MAX_NAME_CHARS)
        if number is None or not name or identifier in seen_ids or number in seen_numbers:
            raise ProtocolError("Invalid or duplicate catalogue channel")
        shift = row.get("shift", 0)
        if shift is not None:
            shift = _int(shift, -86_400, 86_400)
            if shift is None:
                raise ProtocolError("Invalid catalogue time shift")
        else:
            shift = 0
        hours = row.get("archiveHours", 0)
        if hours is not None:
            hours = _int(hours, 0, MAX_ARCHIVE_HOURS)
            if hours is None:
                raise ProtocolError("Invalid catalogue archive retention")
        else:
            hours = 0
        for key, limit in (("tvgId", MAX_NAME_CHARS), ("tvgName", MAX_NAME_CHARS)):
            if row.get(key) is not None and not isinstance(row[key], str):
                raise ProtocolError("Invalid catalogue channel metadata")
            if isinstance(row.get(key), str) and len(row[key]) > limit:
                raise ProtocolError("Catalogue channel metadata is too long")
        seen_ids.add(identifier)
        seen_numbers.add(number)
        channels.append(
            CatalogChannel(
                id=identifier,
                number=number,
                name=name,
                tvg_id=row.get("tvgId") or "",
                tvg_name=row.get("tvgName") or "",
                shift=shift,
                archive_hours=hours,
            )
        )

    archive_version = 1
    archive_revision = ""
    archive = payload.get("archive")
    if archive is not None:
        if not isinstance(archive, dict):
            raise ProtocolError("Invalid catalogue archive metadata")
        version = _int(archive.get("version"), 1, 1)
        if version is None:
            raise ProtocolError("Invalid catalogue archive version")
        archive_version = version
        candidate = archive.get("revision")
        if candidate is not None:
            if not isinstance(candidate, str) or not _CATALOG.fullmatch(candidate):
                raise ProtocolError("Invalid catalogue archive revision")
            archive_revision = candidate

    channels.sort(key=lambda channel: channel.number)
    return Catalog(
        revision=revision,
        channels=tuple(channels),
        archive_version=archive_version,
        archive_revision=archive_revision,
    )


async def async_read(client: OttplayClient, device_id: str) -> Catalog:
    """Read and validate the player's catalogue; an unsupported player is empty."""
    try:
        payload = await client.async_call(device_id, "epg_catalog", {})
    except CommandRejected, CommandUnsupported:
        # A player without catalogue support still exposes status and commands.
        return Catalog(revision="", channels=())
    return parse(payload)
