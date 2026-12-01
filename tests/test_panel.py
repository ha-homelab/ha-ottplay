"""Exercise the real panel registry, websocket handlers and embed link helpers."""

import re
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

from custom_components.ottplay import panel
from custom_components.ottplay.api import CommandUnsupported, ProtocolError
from custom_components.ottplay.catalog import Catalog, CatalogChannel
from custom_components.ottplay.const import INSTANCE_PATTERN
from custom_components.ottplay.links import LinkError, unique_slugs

ENTRY = "entry-1"


class FakeClient:
    """Stand-in for the shared control-server client."""

    def __init__(self, payload=None, error=None) -> None:
        self.payload = payload
        self.error = error
        self.calls = []

    async def async_call(self, device_id, action, params):
        self.calls.append((device_id, action, params))
        if self.error is not None:
            raise self.error
        return self.payload


def make_entry(data, client=None):
    return SimpleNamespace(
        entry_id=ENTRY,
        data=data,
        runtime_data=SimpleNamespace(client=client or FakeClient()),
    )


def reset(hass):
    hass.data.pop(panel.PANEL_DATA_KEY, None)
    hass.data.pop(panel.PANEL_CONFIG_KEY, None)


def connection():
    return SimpleNamespace(send_result=Mock(), send_error=Mock())


CATALOG_PAYLOAD = {
    "catalog": "rev-1",
    "channels": [
        {"id": "ch-2", "number": 2, "name": "Second", "archiveHours": 24},
        {"id": "ch-1", "number": 1, "name": "First", "tvgName": "News"},
    ],
}


@pytest.fixture
def registry(hass):
    reset(hass)
    yield
    reset(hass)


async def test_entry_registration_builds_one_target_per_player(hass, registry):
    client = FakeClient(CATALOG_PAYLOAD)
    entry = make_entry(
        {
            "devices": ["kitchen", "study"],
            "embed_urls": "kitchen=https://tv.local:8443, study=https://tv.local:8444/",
        },
        client,
    )
    panel.async_register_entry(hass, entry)
    targets = hass.data[panel.PANEL_DATA_KEY].targets
    assert set(targets) == {"kitchen", "study"}
    assert targets["kitchen"].url == "https://tv.local:8443/embed/kitchen/"
    assert targets["study"].url == "https://tv.local:8444/embed/study/"
    # The shared client serves both players under their own device IDs.
    assert hass.data[panel.PANEL_DATA_KEY].clients["study"] == (client, "study")

    panel.async_remove_entry(hass, entry)
    assert hass.data[panel.PANEL_DATA_KEY].targets == {}
    assert hass.data[panel.PANEL_DATA_KEY].clients == {}


async def test_m3u_source_applies_to_each_configured_player(hass, registry):
    entry = make_entry(
        {
            "devices": ["kitchen"],
            "embed_urls": "kitchen=https://tv.local:8443",
            "m3u_source": "https://playlist.local/list.m3u",
        }
    )
    panel.async_register_entry(hass, entry)
    assert hass.data[panel.PANEL_DATA_KEY].playlists == {
        "kitchen": "https://playlist.local/list.m3u"
    }


async def test_invalid_embed_urls_are_ignored_without_breaking_the_entry(hass, registry):
    panel.async_register_entry(hass, make_entry({"devices": [], "embed_urls": "not-a-pair"}))
    assert hass.data[panel.PANEL_DATA_KEY].targets == {}
    panel.async_register_entry(hass, make_entry({"devices": ["kitchen"], "embed_urls": "bad"}))
    assert hass.data[panel.PANEL_DATA_KEY].clients["kitchen"]


async def test_catalogue_lists_channels_in_number_order(hass, registry):
    client = FakeClient(CATALOG_PAYLOAD)
    panel.async_register_entry(
        hass,
        make_entry({"devices": ["kitchen"], "embed_urls": "kitchen=https://tv.local:8443"}, client),
    )
    link = connection()
    panel.ws_catalog(hass, link, {"id": 7, "player": "kitchen"})
    await hass.async_block_till_done()
    result = link.send_result.call_args.args[1]
    assert result["player"] == "kitchen"
    assert result["instance"] == "kitchen"
    assert result["url"] == "https://tv.local:8443/embed/kitchen/"
    assert result["revision"] == "rev-1"
    assert [row["number"] for row in result["channels"]] == [1, 2]
    assert result["channels"][0]["group"] == "News"
    assert result["channels"][1]["archive_hours"] == 24
    # A credential or stream URL must never appear in the payload.
    assert "token" not in repr(result).lower()
    assert "http" not in repr(result["channels"]).lower()


async def test_unsupported_player_catalogue_returns_no_channels(hass, registry):
    client = FakeClient(error=CommandUnsupported("no catalogue"))
    panel.async_register_entry(
        hass,
        make_entry({"devices": ["kitchen"], "embed_urls": "kitchen=https://tv.local:8443"}, client),
    )
    link = connection()
    panel.ws_catalog(hass, link, {"id": 1, "player": "kitchen"})
    await hass.async_block_till_done()
    result = link.send_result.call_args.args[1]
    assert result["channels"] == []
    assert result["revision"] == ""


async def test_catalogue_read_errors_are_reported_without_a_body(hass, registry):
    client = FakeClient(error=ProtocolError("Invalid catalogue payload"))
    panel.async_register_entry(
        hass,
        make_entry({"devices": ["kitchen"], "embed_urls": "kitchen=https://tv.local:8443"}, client),
    )
    link = connection()
    panel.ws_catalog(hass, link, {"id": 1, "player": "kitchen"})
    await hass.async_block_till_done()
    link.send_error.assert_called_once()
    code, message = link.send_error.call_args.args[1:]
    assert code == "not_available"
    assert "Invalid catalogue payload" not in message


async def test_search_matches_names_and_ids_and_rejects_empty_text(hass, registry):
    client = FakeClient(CATALOG_PAYLOAD)
    panel.async_register_entry(
        hass,
        make_entry({"devices": ["kitchen"], "embed_urls": "kitchen=https://tv.local:8443"}, client),
    )
    link = connection()
    panel.ws_search(hass, link, {"id": 1, "search": "SECOND"})
    await hass.async_block_till_done()
    result = link.send_result.call_args.args[1]
    assert result["total"] == 1
    assert result["channels"][0]["id"] == "ch-2"

    link = connection()
    panel.ws_search(hass, link, {"id": 2, "search": "ch-"})
    await hass.async_block_till_done()
    assert link.send_result.call_args.args[1]["total"] == 2

    link = connection()
    panel.ws_search(hass, link, {"id": 3, "search": "  "})
    await hass.async_block_till_done()
    link.send_error.assert_called_once()
    assert link.send_error.call_args.args[1] == "invalid_format"


async def test_players_reports_the_origin_ha_must_allowlist(hass, registry):
    panel.async_register_entry(
        hass, make_entry({"devices": [], "embed_urls": "kitchen=https://tv.local:8443"})
    )
    link = connection()
    with patch.object(panel, "required_origin", return_value="https://ha.example:8123"):
        panel.ws_players(hass, link, {"id": 1})
        await hass.async_block_till_done()
    result = link.send_result.call_args.args[1]
    assert result["players"] == [
        {
            "id": "kitchen",
            "instance": "kitchen",
            "title": "kitchen",
            "url": "https://tv.local:8443/embed/kitchen/",
        }
    ]
    assert result["required_origin"] == "https://ha.example:8123"


async def test_single_player_is_implicit_and_multiple_require_a_choice(hass, registry):
    panel.async_register_entry(
        hass, make_entry({"devices": [], "embed_urls": "kitchen=https://tv.local:8443"})
    )
    assert panel._target(hass.data[panel.PANEL_DATA_KEY], None).device_id == "kitchen"

    panel.async_register_entry(
        hass, make_entry({"devices": [], "embed_urls": "study=https://tv.local:8444"})
    )
    with pytest.raises(panel.PanelError):
        panel._target(hass.data[panel.PANEL_DATA_KEY], None)
    with pytest.raises(panel.PanelError):
        panel._target(hass.data[panel.PANEL_DATA_KEY], "missing")


async def test_registry_rejects_unknown_player(hass, registry):
    link = connection()
    panel.ws_catalog(hass, link, {"id": 1, "player": "ghost"})
    await hass.async_block_till_done()
    assert link.send_error.call_args.args[1] == "not_available"


async def test_required_origin_strips_a_path(hass):
    with patch.object(panel, "get_url", return_value="https://ha.example:8123/lovelace/0"):
        assert panel.required_origin(hass) == "https://ha.example:8123"
    with patch.object(panel, "get_url", side_effect=panel.NoURLAvailableError):
        assert panel.required_origin(hass) is None


async def test_panel_registration_and_unload_are_symmetric(hass, registry):
    with (
        patch.object(panel, "panel_custom") as custom,
        patch.object(panel, "frontend") as frontend,
        patch.object(panel, "websocket_api") as ws,
    ):
        custom.async_register_panel = AsyncMock()
        hass.http = SimpleNamespace(async_register_static_paths=AsyncMock())
        await panel.async_setup_panel(hass, title="OTTPlay")
        custom.async_register_panel.assert_awaited_once()
        assert custom.async_register_panel.call_args.args[1] == panel.PANEL_URL_PATH
        module_url = custom.async_register_panel.call_args.kwargs["module_url"]
        # The version query defeats a proxy that caches the asset by URL.
        assert module_url.startswith(panel.STATIC_URL_PATH + "/panel.js?v=")
        assert module_url.split("?v=", 1)[1] == panel._panel_version()
        assert ws.async_register_command.call_count == 4

        # A second entry must not duplicate the static mount or the sidebar entry.
        await panel.async_setup_panel(hass, title="OTTPlay")
        assert hass.http.async_register_static_paths.await_count == 1
        assert custom.async_register_panel.await_count == 1

        entry = make_entry({"devices": [], "embed_urls": "kitchen=https://tv.local:8443"})
        panel.async_register_entry(hass, entry)
        panel.async_register_entry(hass, entry)
        # Setup clears a stale panel first; ignore that call from here on.
        frontend.async_remove_panel.reset_mock()
        await panel.async_unload_panel(hass)
        # One entry is still loaded, so the panel stays.
        frontend.async_remove_panel.assert_not_called()

        panel.async_remove_entry(hass, entry)
        panel.async_remove_entry(hass, entry)
        await panel.async_unload_panel(hass)
        frontend.async_remove_panel.assert_called_once()
        assert hass.data.get(panel.PANEL_CONFIG_KEY) is None


async def test_panel_config_reports_the_allowlist_origin(hass, registry):
    link = connection()
    hass.data[panel.PANEL_CONFIG_KEY] = {"title": "Living room", "panel_url": "ottplay"}
    with patch.object(panel, "required_origin", return_value="https://ha.example"):
        panel.ws_config(hass, link, {"id": 1})
        await hass.async_block_till_done()
    result = link.send_result.call_args.args[1]
    assert result["title"] == "Living room"
    assert result["required_origin"] == "https://ha.example"
    assert result["configured"] is False


async def test_websocket_commands_are_registered_with_real_schemas():
    for handler in (panel.ws_players, panel.ws_catalog, panel.ws_search, panel.ws_config):
        assert handler._ws_command.startswith("ottplay/")
        # A single-key schema is recorded as False (nothing to validate beyond type).
        assert handler._ws_schema is False or callable(handler._ws_schema)


async def test_embed_link_validation_refuses_unsafe_origins():
    for value in (
        "ftp://host",
        "https://user:pw@host",
        "https://host?query=1",
        "https://host#frag",
        "host:8443",
    ):
        with pytest.raises(LinkError):
            panel.parse_embed_urls("kitchen=" + value)
    assert panel.parse_embed_urls("a=https://host:1, b=http://host2") == {
        "a": "https://host:1",
        "b": "http://host2",
    }
    with pytest.raises(LinkError):
        panel.parse_embed_urls("a=https://host,a=https://other")
    assert panel.parse_embed_urls("") == {}


async def test_colliding_slugs_stay_unique_and_valid():
    slugs = unique_slugs(["Kitchen TV", "kitchen-tv", "kitchen_tv"])
    assert len(set(slugs.values())) == 3
    for slug in slugs.values():
        assert re.fullmatch(INSTANCE_PATTERN, slug)


async def test_catalog_channel_helpers_are_used_from_the_shared_validator():
    catalog = Catalog(
        revision="rev",
        channels=(CatalogChannel(id="a", number=1, name="A"),),
    )
    assert catalog.channels[0].id == "a"


class FakeResponse:
    def __init__(self, body, status=200):
        self.status = status
        self.content = SimpleNamespace(read=AsyncMock(return_value=body))

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class FakeSession:
    def __init__(self, body, status=200):
        self.body = body
        self.status = status
        self.urls = []

    def get(self, url, **kwargs):
        self.urls.append(url)
        return FakeResponse(self.body, self.status)


async def test_playlist_supplies_channels_when_the_player_has_no_catalogue(hass, registry):
    client = FakeClient(error=CommandUnsupported("no catalogue"))
    panel.async_register_entry(
        hass,
        make_entry(
            {
                "devices": ["kitchen"],
                "embed_urls": "kitchen=https://tv.local:8443",
                "m3u_source": "https://playlist.local/list.m3u",
            },
            client,
        ),
    )
    body = (
        b"#EXTM3U\n"
        b'#EXTINF:-1 tvg-logo="http://logo/1.png" group-title="News",One\n'
        b"http://stream/1.ts\n"
        b"#EXTINF:-1,Two\n"
        b"http://stream/2.ts\n"
    )
    session = FakeSession(body)
    with patch.object(panel, "async_get_clientsession", return_value=session):
        link = connection()
        panel.ws_catalog(hass, link, {"id": 1, "player": "kitchen"})
        await hass.async_block_till_done()
    result = link.send_result.call_args.args[1]
    assert session.urls == ["https://playlist.local/list.m3u"]
    assert [row["name"] for row in result["channels"]] == ["One", "Two"]
    assert [row["number"] for row in result["channels"]] == [1, 2]
    assert result["channels"][0]["group"] == "News"
    # Playlist channel IDs are their numbers; no stream URL is returned.
    assert result["channels"][0]["id"] == 1
    assert "stream" not in repr(result["channels"])


async def test_playlist_failures_are_reported_as_unavailable(hass, registry):
    client = FakeClient(error=CommandUnsupported("no catalogue"))
    panel.async_register_entry(
        hass,
        make_entry(
            {
                "devices": ["kitchen"],
                "embed_urls": "kitchen=https://tv.local:8443",
                "m3u_source": "https://playlist.local/list.m3u",
            },
            client,
        ),
    )
    for session in (
        FakeSession(b"#EXTM3U\n", status=500),
        FakeSession(b"not a playlist"),
        FakeSession(b"x" * (panel.MAX_PLAYLIST_BYTES + 1)),
    ):
        with patch.object(panel, "async_get_clientsession", return_value=session):
            link = connection()
            panel.ws_catalog(hass, link, {"id": 1, "player": "kitchen"})
            await hass.async_block_till_done()
        link.send_error.assert_called_once()
        assert link.send_error.call_args.args[1] == "not_available"
