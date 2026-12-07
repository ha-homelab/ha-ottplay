# Architecture and tradeoffs

![Architecture](diagrams/architecture.svg)

A single HA config entry represents one controller. The shared coordinator
updates device entities from its registered-player inventory or explicit
restricted-operator list. Requests use the existing asynchronous controller API:
submit once, wait for the same request ID, then validate the response.
A player restart changes its runtime ID; runtime-bound inspection must be refreshed.

The controller's `last_seen` is only connection evidence. Playback state comes
from `inspect` / `doctor` and numeric playback observations. Capabilities determine
which actions are advertised. Unsupported telemetry remains unknown rather than
being guessed from a sent command. Offline players cannot stall discovery of others.

## Viewing surface

Two surfaces share one config entry and one client:

- **Control** — the `media_player` and `remote` entities, unchanged: they act on
  the player through the control server and report its observations.
- **Viewing** — a `panel_custom` sidebar page that frames each player's own
  `/embed/<instance>/` route. The frame is an independent player instance with
  its own storage namespace and device identity, so it never mirrors the TV.

The panel talks to Home Assistant over four WebSocket commands (`players`,
`catalog`, `search`, `panel_config`) and returns catalogue metadata plus the embed
URL only. Credentials stay in Home Assistant; a frame gets configuration through
the player's documented `postMessage` bridge, never through a URL. Framing works
only when the player's `--embed-ancestor` allowlist contains the HA origin, which
the panel reports verbatim.

Home Assistant installs no `Content-Security-Policy` on its responses, so framing
a player needs no permission on the Home Assistant side. The only server-supplied
framing header, `X-Frame-Options: SAMEORIGIN`, governs who may frame Home
Assistant. The constraint that matters is the player's own `frame-ancestors`,
which the panel reports as a single origin. When the Home Assistant page is HTTPS
and the player is HTTP, the browser refuses the frame before any request; the
panel detects the mismatch and explains it rather than rendering a blank frame.

The integration deliberately has no `media_source` platform: `async_resolve_media`
must return a playable stream URL, and this protocol intentionally never exposes
one. Framing the player's own page is the only honest way to show video.

## Why this design

**Direct integration:** reuses the installed controller, needs no new daemon,
creates native HA entities and shares polling among entities.

**MQTT bridge:** adds a service, credentials and state synchronization. HA's
[MQTT integration](https://www.home-assistant.io/integrations/mqtt/) does not provide
a native MQTT media-player discovery platform. It would still require a custom
media-player implementation or a less expressive abstraction.

**Connect to every TV:** requires per-platform listeners/network reachability and
additional credentials, bypassing the controller already paired with those players.

## Trust and lifecycle

The controller already has the player connection. HA receives only its own
operator token (recommended) and configured device IDs. Automatic full-registry
mode requires administrator credentials under the current server API.

All I/O is asynchronous and bounded. Polling is budgeted; a slow/offline player
must not create an unbounded task or request backlog. Unloading an entry removes
listeners and cancels its work. There is no periodic mutation and no automatic
retry of uncertain commands.

This project uses the official HA
[coordinator pattern](https://developers.home-assistant.io/docs/integration_fetching_data/),
[media-player contract](https://developers.home-assistant.io/docs/core/entity/media-player/)
and [configuration flow](https://developers.home-assistant.io/docs/config_entries_config_flow_handler/).
