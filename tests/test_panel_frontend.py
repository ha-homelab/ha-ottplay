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


def test_switching_players_reloads_the_frame_and_drops_the_old_document():
    source = PANEL_JS.read_text()
    # A reused frame would keep the previous origin loaded while the panel
    # validated replies against the new one.
    assert "this._frameUrl !== this._channelsUrl" in source
    assert "this._frameUrl = this._channelsUrl" in source
    # Readiness, queued playback and in-flight requests belong to one document.
    assert "_forgetFrame()" in source
    assert "The player frame was replaced" in source
    assert "this._frame.onload = () => this._forgetFrame()" in source


def test_panel_never_sends_credentials_over_the_bridge():
    source = PANEL_JS.read_text()
    # No bridge operation that would carry a token, and no token-shaped field.
    assert '_request("configure"' not in source
    assert '"configure"' not in source
    assert "token:" not in source
    # The only operation the panel posts is a channel selection.
    ops = re.findall(r'_request\("([A-Za-z]+)"', source)
    assert ops == ["playChannel"], ops


def test_failure_message_is_shown_but_the_code_stays_authoritative():
    source = PANEL_JS.read_text()
    # The bridge sends a stable code plus an optional human message.
    assert "data.message" in source
    assert "data.error" in source
    assert "request failed" in source


def test_mixed_content_is_explained_instead_of_showing_an_empty_frame():
    source = PANEL_JS.read_text()
    # A browser blocks this before the player sees a request, so the panel must
    # say so rather than render a blank box.
    assert "_isMixedContent" in source
    assert 'page === "https:" && target === "http:"' in source
    assert "Player address blocked" in source
    assert "Serve the player over HTTPS" in source


def test_placeholder_title_is_applied():
    source = PANEL_JS.read_text()
    # Every call site passes a heading; the setter must actually use it.
    assert 'id="placeholder-title"' in source
    assert 'getElementById("placeholder-title")' in source
    assert "heading.textContent = title" in source


def test_an_unconfigured_instance_is_still_framed():
    source = PANEL_JS.read_text()
    # A new instance has no catalogue until it is configured on its own profile.
    # Refusing to frame it would leave no way to configure it from the panel.
    assert "_playerUrl(playerId)" in source
    assert "this._channelsUrl = this._playerUrl(player)" in source
    assert "Configure it here" in source


def test_a_catalogue_failure_frames_the_player_instead_of_hiding_it():
    source = PANEL_JS.read_text()
    marker = 'this._setNotice("Channels are unavailable: "'
    assert marker in source
    tail = source.split(marker, 1)[1][:600]
    # The error path must reach the frame, not stop at a placeholder.
    assert "_showFrame()" in tail


def test_panel_fills_the_viewport_instead_of_shrink_wrapping_its_content():
    """HA's ha-panel-custom is height:auto, so a percentage host height collapses."""
    style = re.search(r"const STYLE = `(.*?)`;", PANEL_JS.read_text(), re.S)
    assert style is not None
    css = style.group(1)
    host = re.search(r":host\{([^}]*)\}", css)
    assert host is not None
    host_rules = host.group(1)
    # A percentage height resolves against an auto-height ancestor and squeezes
    # the frame into a short strip, which is the defect this guards.
    assert not re.search(r"(?:^|;)height:100%", host_rules)
    assert "100dvh" in host_rules
    assert "max-height:100%" in host_rules
    # Flex children must be allowed to shrink below their content size.
    assert "min-height:0" in re.search(r"\.body\{([^}]*)\}", css).group(1)
    assert "min-height:0" in re.search(r"\.stage\{([^}]*)\}", css).group(1)


def test_panel_measures_its_own_height_from_the_window():
    """The frame must not depend on an ancestor giving the host a height."""
    source = PANEL_JS.read_text()
    assert "_startFit()" in source
    assert "this.style.height = height" in source
    # Markers that the fit is scheduled, cleaned up and re-measured.
    assert 'window.addEventListener("resize", this._fit)' in source
    assert "this._fitObserver.disconnect()" in source
    assert "window.innerHeight - rect.top" in source
