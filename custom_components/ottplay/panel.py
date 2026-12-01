"""Sidebar panel and WebSocket API for browsing players inside Home Assistant.

The panel is a Home Assistant-native view. It lists the configured players and
the channels each player owns, and renders one independent embedded player per
entry in a frame. It never receives a credential or a provider stream URL: the
channel list comes from the player's own ``epg_catalog`` receipt (or, for a
player without catalogue support, from a playlist the operator configured), and
the frame loads the player's own embed route.

Framing is only possible when the player server allows the Home Assistant origin
as a frame ancestor. The panel reports that origin so the operator can pass it to
the player's ``--embed-ancestor`` flag; it never guesses or widens it.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import probatio
from aiohttp import ClientError, ClientTimeout, InvalidURL
from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .api import OttplayClient, OttplayError
from .catalog import Catalog, async_read
from .const import (
    CONF_DEVICES,
    CONF_EMBED_URLS,
    CONF_M3U_SOURCE,
    DOMAIN,
    PANEL_CONFIG_KEY,
    PANEL_DATA_KEY,
)
from .links import LinkError, parse_embed_urls, unique_slugs
from .m3u import Channel as PlaylistChannel
from .m3u import PlaylistError
from .m3u import parse as parse_playlist

_LOGGER = logging.getLogger(__name__)

PANEL_URL_PATH = "ottplay"
PANEL_NAME = "ottplay-panel"
STATIC_URL_PATH = "/ottplay_static"
FRONTEND_DIR = "frontend"

MAX_PLAYLIST_BYTES = 8 * 1024 * 1024
MAX_PLAYLIST_CHANNELS = 2000
MAX_SEARCH_RESULTS = 200
MAX_SEARCH_CHARS = 256
_PLAYLIST_TIMEOUT = ClientTimeout(total=20, connect=10)


class PanelError(ValueError):
    """A panel request cannot be answered as asked."""


@dataclass(frozen=True, slots=True)
class EmbedTarget:
    """One player exposed by the panel, with its own origin and instance slug."""

    device_id: str
    instance: str
    embed_url: str
    title: str

    @property
    def url(self) -> str:
        """The instance's own embed route; the frame adds no credential."""
        return f"{self.embed_url}/embed/{self.instance}/"


@dataclass
class _Registry:
    """Everything the panel needs, rebuilt whenever an entry changes."""

    clients: dict[str, tuple[OttplayClient, str]] = field(default_factory=dict)
    targets: dict[str, EmbedTarget] = field(default_factory=dict)
    # Playlist fallback is per player, so a player without catalogue support can
    # still be browsed when the operator supplied a source for it.
    playlists: dict[str, str] = field(default_factory=dict)
    # Entries still holding the panel open; the panel is removed only at zero so
    # one entry unloading cannot take the sidebar away from another.
    loaded: int = 0
    assets_registered: bool = False
    panel_registered: bool = False


@callback
def _registry(hass: HomeAssistant) -> _Registry:
    registry = hass.data.get(PANEL_DATA_KEY)
    if not isinstance(registry, _Registry):
        registry = _Registry()
        hass.data[PANEL_DATA_KEY] = registry
    return registry


@callback
def async_register_entry(hass: HomeAssistant, entry: Any) -> None:
    """Add one config entry's players to the panel registry."""
    registry = _registry(hass)
    registry.loaded += 1
    client: OttplayClient = entry.runtime_data.client
    try:
        embed_urls = parse_embed_urls(entry.data.get(CONF_EMBED_URLS, ""))
    except LinkError:
        _LOGGER.warning("Ignoring invalid embed URLs in an OTTPlay entry")
        embed_urls = {}
    device_ids = list(entry.data.get(CONF_DEVICES) or [])
    slugs = unique_slugs(list(dict.fromkeys([*device_ids, *embed_urls, *registry.targets])))
    for device_id in device_ids:
        registry.clients[device_id] = (client, device_id)
    source = entry.data.get(CONF_M3U_SOURCE)
    for device_id in [*device_ids, *embed_urls]:
        if source:
            registry.playlists[device_id] = source
        else:
            registry.playlists.pop(device_id, None)
    for device_id, url in embed_urls.items():
        registry.clients.setdefault(device_id, (client, device_id))
        registry.targets[device_id] = EmbedTarget(
            device_id=device_id,
            instance=slugs[device_id],
            embed_url=url,
            title=device_id,
        )


@callback
def async_remove_entry(hass: HomeAssistant, entry: Any) -> None:
    """Drop one config entry's players, keeping other entries untouched."""
    registry = _registry(hass)
    registry.loaded = max(0, registry.loaded - 1)
    try:
        embed_urls = parse_embed_urls(entry.data.get(CONF_EMBED_URLS, ""))
    except LinkError:
        embed_urls = {}
    for device_id in [*embed_urls, *(entry.data.get(CONF_DEVICES) or [])]:
        registry.targets.pop(device_id, None)
        registry.clients.pop(device_id, None)
        registry.playlists.pop(device_id, None)


async def async_setup_panel(hass: HomeAssistant, *, title: str = "OTTPlay") -> None:
    """Register static files, the sidebar panel and the WebSocket commands."""
    registry = _registry(hass)
    if not registry.assets_registered:
        directory = Path(__file__).parent / FRONTEND_DIR
        # Panels need the HTTP component; without it the commands below are still
        # registered, but there is no module or static path to serve.
        if hass.http is None:
            _LOGGER.warning("The HTTP component is unavailable; the panel is not served")
        else:
            await hass.http.async_register_static_paths(
                [StaticPathConfig(STATIC_URL_PATH, str(directory), cache_headers=False)]
            )
            registry.assets_registered = True
    for command in (ws_players, ws_catalog, ws_search, ws_config):
        websocket_api.async_register_command(hass, command)
    hass.data[PANEL_CONFIG_KEY] = {"title": title, "panel_url": PANEL_URL_PATH}
    if registry.panel_registered or not registry.assets_registered:
        return
    frontend.async_remove_panel(hass, PANEL_URL_PATH, warn_if_unknown=False)
    await panel_custom.async_register_panel(
        hass,
        PANEL_URL_PATH,
        PANEL_NAME,
        sidebar_title=title,
        sidebar_icon="mdi:television",
        # The asset is served with no cache headers, but a reverse proxy in front
        # of Home Assistant may still cache it by URL. The version makes the URL
        # change with every release, so an upgraded panel is never served from a
        # stale cache entry.
        module_url=f"{STATIC_URL_PATH}/panel.js?v={_panel_version()}",
        require_admin=False,
        config={"panel_url": PANEL_URL_PATH},
    )
    registry.panel_registered = True


@lru_cache(maxsize=1)
def _panel_version() -> str:
    """Return the integration version, or a fixed fallback if it cannot be read."""
    try:
        raw = (Path(__file__).parent / "manifest.json").read_text(encoding="utf-8")
        value = json.loads(raw).get("version")
    except OSError, ValueError:
        return "0"
    return value if isinstance(value, str) and value else "0"


async def async_unload_panel(hass: HomeAssistant) -> None:
    """Remove the sidebar registration once the last entry has unloaded."""
    registry = _registry(hass)
    if registry.loaded:
        return
    if registry.panel_registered:
        frontend.async_remove_panel(hass, PANEL_URL_PATH, warn_if_unknown=False)
        registry.panel_registered = False
    hass.data.pop(PANEL_CONFIG_KEY, None)


@callback
def required_origin(hass: HomeAssistant) -> str | None:
    """The origin the player's frame allowlist must contain, if HA knows one."""
    for prefer_external in (False, True):
        try:
            url = get_url(hass, prefer_external=prefer_external)
        except NoURLAvailableError:
            continue
        parsed = urlsplit(url)
        if parsed.scheme and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}"
    return None


async def _playlist_channels(
    hass: HomeAssistant, registry: _Registry, device_id: str
) -> list[PlaylistChannel]:
    """Fetch and parse the configured playlist for a player, if any."""
    source = registry.playlists.get(device_id)
    if not source:
        return []
    if not re.fullmatch(r"https?://[^\s]+", source):
        raise PanelError("The configured playlist source is not an HTTP(S) URL")
    session = async_get_clientsession(hass)
    try:
        async with session.get(source, timeout=_PLAYLIST_TIMEOUT, allow_redirects=True) as response:
            if response.status != 200:
                raise PanelError("The playlist source refused the request")
            body = await response.content.read(MAX_PLAYLIST_BYTES + 1)
    except ClientError, InvalidURL, TimeoutError, OSError:
        raise PanelError("The playlist source is unreachable") from None
    if len(body) > MAX_PLAYLIST_BYTES:
        raise PanelError("The playlist is too large")
    try:
        text = body.decode("utf-8", "replace")
    except UnicodeError, LookupError:
        raise PanelError("The playlist is not readable") from None
    try:
        return parse_playlist(text)
    except PlaylistError:
        raise PanelError("The playlist has no playable channels") from None


async def _channels(
    hass: HomeAssistant, registry: _Registry, device_id: str
) -> tuple[Catalog, list[dict[str, Any]]]:
    """Prefer the player-owned catalogue, falling back to a configured playlist."""
    client = registry.clients.get(device_id)
    if client is None:
        raise PanelError("Unknown player")
    try:
        catalog = await async_read(client[0], client[1])
    except OttplayError:
        raise PanelError("Player catalogue unavailable") from None
    if catalog.channels:
        return catalog, [
            {
                "id": channel.id,
                "number": channel.number,
                "name": channel.name,
                "group": channel.tvg_name or "",
                "archive_hours": channel.archive_hours,
            }
            for channel in catalog.channels
        ]
    playlist = await _playlist_channels(hass, registry, device_id)
    if not playlist:
        return catalog, []
    return catalog, [
        {
            "id": channel.number,
            "number": channel.number,
            "name": channel.name,
            "group": channel.group,
            "archive_hours": 0,
        }
        for channel in playlist[:MAX_PLAYLIST_CHANNELS]
    ]


def _target(registry: _Registry, requested: Any) -> EmbedTarget:
    """Select the requested player, or the single configured one."""
    if not isinstance(requested, str) or not requested:
        if len(registry.targets) == 1:
            return next(iter(registry.targets.values()))
        raise PanelError("Choose a player")
    target = registry.targets.get(requested)
    if target is None:
        raise PanelError("Unknown player")
    return target


@websocket_api.websocket_command({probatio.Required("type"): f"{DOMAIN}/players"})
@websocket_api.async_response
async def ws_players(hass, connection, msg) -> None:
    """List players, their embed routes and the origin to allowlist."""
    registry = _registry(hass)
    connection.send_result(
        msg["id"],
        {
            "players": [
                {
                    "id": target.device_id,
                    "instance": target.instance,
                    "title": target.title,
                    "url": target.url,
                }
                for target in sorted(registry.targets.values(), key=lambda row: row.title)
            ],
            "required_origin": required_origin(hass),
        },
    )


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/catalog",
        probatio.Optional("player"): str,
    }
)
@websocket_api.async_response
async def ws_catalog(hass, connection, msg) -> None:
    """Return one player's channels, with no credential or stream URL."""
    registry = _registry(hass)
    try:
        target = _target(registry, msg.get("player"))
        catalog, channels = await _channels(hass, registry, target.device_id)
    except PanelError as err:
        connection.send_error(msg["id"], "not_available", str(err))
        return
    connection.send_result(
        msg["id"],
        {
            "player": target.device_id,
            "instance": target.instance,
            "url": target.url,
            "revision": catalog.revision,
            "archive": {
                "version": catalog.archive_version,
                "revision": catalog.archive_revision,
            },
            "channels": channels,
        },
    )


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/search",
        probatio.Required("search"): str,
        probatio.Optional("player"): str,
    }
)
@websocket_api.async_response
async def ws_search(hass, connection, msg) -> None:
    """Search one player's channels by name or identifier."""
    needle = msg["search"].strip().casefold()
    if not needle or len(needle) > MAX_SEARCH_CHARS:
        connection.send_error(msg["id"], "invalid_format", "Search text is invalid")
        return
    registry = _registry(hass)
    try:
        target = _target(registry, msg.get("player"))
        _, channels = await _channels(hass, registry, target.device_id)
    except PanelError as err:
        connection.send_error(msg["id"], "not_available", str(err))
        return
    matches = [
        channel
        for channel in channels
        if needle in channel["name"].casefold() or needle in str(channel["id"]).casefold()
    ]
    connection.send_result(
        msg["id"],
        {
            "player": target.device_id,
            "channels": matches[:MAX_SEARCH_RESULTS],
            "total": len(matches),
        },
    )


@websocket_api.websocket_command({probatio.Required("type"): f"{DOMAIN}/panel_config"})
@websocket_api.async_response
async def ws_config(hass, connection, msg) -> None:
    """Return the panel bootstrap: title and the origin to allowlist only."""
    config = hass.data.get(PANEL_CONFIG_KEY) or {}
    connection.send_result(
        msg["id"],
        {
            "title": config.get("title") or "OTTPlay",
            "panel_url": config.get("panel_url") or PANEL_URL_PATH,
            "required_origin": required_origin(hass),
            "configured": bool(_registry(hass).targets),
        },
    )
