"""Shared constants for the OTTPlay integration."""

DOMAIN = "ottplay"
CONF_DEVICES = "devices"
CONF_EMBED_URLS = "embed_urls"
CONF_M3U_SOURCE = "m3u_source"
# An embedded player instance is addressed by a slug the server validates.
INSTANCE_PATTERN = r"[a-z0-9][a-z0-9_-]{0,31}"
INSTANCE_MAX = 32
PANEL_TITLE = "OTTPlay"
PANEL_DATA_KEY = "ottplay_panel"
PANEL_CONFIG_KEY = "ottplay_panel_config"
DEFAULT_SCAN_INTERVAL = 30
REQUEST_TIMEOUT = 15
MAX_DEVICES = 64
DEVICE_ID_PATTERN = r"[A-Za-z0-9_.:-]{1,128}"
INPUT_KEYS = (
    "up",
    "down",
    "left",
    "right",
    "ok",
    "back",
    "menu",
    "settings",
    "channels",
    "guide",
    "info",
    "channel_up",
    "channel_down",
    "volume_up",
    "volume_down",
    "mute",
    "play_pause",
    "audio",
    "aspect",
    "zoom",
    "pip",
    "fullscreen",
)
REQUIRED_ACTIONS = (
    "status",
    "capabilities",
    "inspect",
    "play",
    "command.set_volume",
    "playback.pause",
    "playback.resume",
    "playback.seek",
    "playback.previous_channel",
    "playback.next_channel",
    "playback.step_channel",
    # The sidebar panel reads the player-owned channel catalogue; it never
    # requests a source URL or provider secret.
    "epg_catalog",
) + tuple("input." + key for key in INPUT_KEYS)
