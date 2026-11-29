"""Guard the panel frontend asset: syntax, framing safety and no credentials."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

FRONTEND = Path(__file__).parents[1] / "custom_components/ottplay/frontend"
PANEL_JS = FRONTEND / "panel.js"


def test_panel_module_exists_and_defines_the_registered_element():
    source = PANEL_JS.read_text()
    assert "customElements.define(" in source
    # The Python side registers this exact module URL and element name.
    from custom_components.ottplay.panel import PANEL_NAME, STATIC_URL_PATH

    assert f'customElements.define("{PANEL_NAME}"' in source or (
        "customElements.define(PANEL," in source and 'const PANEL = "ottplay-panel"' in source
    )
    from custom_components.ottplay import panel

    assert panel.PANEL_NAME == "ottplay-panel"
    assert STATIC_URL_PATH.endswith("_static")


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_panel_module_parses_as_script():
    result = subprocess.run(
        ["node", "--check", str(PANEL_JS)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_frame_is_sandboxed_and_gets_no_referrer():
    source = PANEL_JS.read_text()
    iframe = re.search(r"<iframe[^>]*>", source)
    assert iframe, "the panel must render a frame for the player"
    tag = iframe.group(0)
    assert "sandbox=" in tag
    assert "allow-scripts" in tag
    assert 'referrerpolicy="no-referrer"' in tag
    # Autoplay inside a muted-start embed needs an explicit permission.
    assert "autoplay" in tag


def test_messages_are_checked_against_the_frame_origin_and_window():
    source = PANEL_JS.read_text()
    assert 'addEventListener("message"' in source
    assert "event.origin !== expected" in source
    assert "event.source !== this._frame.contentWindow" in source
    # Messages are posted to one exact origin, never a wildcard.
    assert "postMessage(" in source
    assert '"*"' not in source


def test_panel_never_builds_a_url_with_a_credential_or_token():
    source = PANEL_JS.read_text()
    for forbidden in ("token=", "access_token", "Bearer ", "password"):
        assert forbidden not in source, forbidden
    # The frame loads the server-provided URL verbatim and adds nothing.
    assert "frame.src = this._channelsUrl" in source


def test_playback_failures_surface_instead_of_becoming_unhandled_rejections():
    source = PANEL_JS.read_text()
    assert ".catch((error) => {" in source
    # Every bridge request is awaited through _play, which reports the failure.
    assert 'this._request("playChannel"' in source
    assert "could not open this channel" in source
