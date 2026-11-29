"""Exercise the real catalogue validator and its client wiring."""

import pytest

from custom_components.ottplay import catalog
from custom_components.ottplay.api import CommandUnsupported, ProtocolError

PAYLOAD = {
    "catalog": "rev-1",
    "channels": [
        {
            "id": "ch-2",
            "number": 2,
            "name": "Two",
            "tvgId": "two.tv",
            "tvgName": "Two HD",
            "shift": 3600,
            "archiveHours": 72,
        },
        {"id": "ch-1", "number": 1, "name": "One"},
    ],
    "archive": {"version": 1, "revision": "rev-1"},
}


def test_parses_and_orders_channels_by_catalogue_number():
    result = catalog.parse(PAYLOAD)
    assert result.revision == "rev-1"
    assert [channel.number for channel in result.channels] == [1, 2]
    assert result.channels[0].name == "One"
    assert result.channels[0].shift == 0
    assert result.channels[0].archive_hours == 0
    assert result.channels[1].tvg_id == "two.tv"
    assert result.channels[1].shift == 3600
    assert result.channels[1].archive_hours == 72
    assert result.archive_version == 1
    assert result.archive_revision == "rev-1"


def test_older_players_may_omit_the_archive_extension():
    result = catalog.parse({"catalog": "rev-2", "channels": []})
    assert result.channels == ()
    assert result.archive_version == 1
    assert result.archive_revision == ""


@pytest.mark.parametrize(
    "mutate",
    [
        lambda payload: payload.update(catalog=""),
        lambda payload: payload.update(catalog="x" * (catalog.MAX_CATALOG_CHARS + 1)),
        lambda payload: payload.update(catalog=7),
        lambda payload: payload.pop("catalog"),
        lambda payload: payload.update(channels="nope"),
        lambda payload: payload.update(channels=[{"id": "a", "number": 0, "name": "A"}]),
        lambda payload: payload.update(channels=[{"id": "a", "number": 1}]),
        lambda payload: payload.update(channels=[{"id": "", "number": 1, "name": "A"}]),
        lambda payload: payload.update(
            channels=[
                {"id": "a", "number": 1, "name": "A"},
                {"id": "b", "number": 1, "name": "B"},
            ]
        ),
        lambda payload: payload.update(
            channels=[
                {"id": "a", "number": 1, "name": "A"},
                {"id": "a", "number": 2, "name": "B"},
            ]
        ),
        lambda payload: payload.update(
            channels=[{"id": "a", "number": 1, "name": "A", "shift": "1h"}]
        ),
        lambda payload: payload.update(
            channels=[{"id": "a", "number": 1, "name": "A", "archiveHours": 145}]
        ),
        lambda payload: payload.update(
            channels=[{"id": "a", "number": 1, "name": "A", "tvgId": 5}]
        ),
        lambda payload: payload.update(archive={"version": 2}),
        lambda payload: payload.update(archive={"version": 1, "revision": ""}),
        lambda payload: payload.update(archive="v1"),
        lambda payload: payload.update(
            channels=[{"id": "a", "number": 1, "name": "A", "shift": True}]
        ),
    ],
)
def test_rejects_protocol_drift(mutate):
    payload = {
        key: (list(value) if isinstance(value, list) else value) for key, value in PAYLOAD.items()
    }
    mutate(payload)
    with pytest.raises(ProtocolError):
        catalog.parse(payload)


def test_channel_list_is_capped():
    rows = [
        {"id": f"ch-{index}", "number": index + 1, "name": f"Ch {index}"}
        for index in range(catalog.MAX_CHANNELS + 1)
    ]
    with pytest.raises(ProtocolError):
        catalog.parse({"catalog": "rev", "channels": rows})


async def test_unsupported_player_returns_an_empty_catalogue():
    class Client:
        async def async_call(self, device_id, action, params):
            assert (device_id, action, params) == ("dev", "epg_catalog", {})
            raise CommandUnsupported("no catalogue")

    result = await catalog.async_read(Client(), "dev")
    assert result.revision == ""
    assert result.channels == ()


async def test_supported_player_is_read_and_validated():
    class Client:
        async def async_call(self, device_id, action, params):
            assert (device_id, action, params) == ("dev", "epg_catalog", {})
            return PAYLOAD

    result = await catalog.async_read(Client(), "dev")
    assert [channel.id for channel in result.channels] == ["ch-1", "ch-2"]
