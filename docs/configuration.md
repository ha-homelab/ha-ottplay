# Configuration and permissions

Configure the integration in Settings → Devices & services. The controller URL
is used by the Home Assistant server, not by your web browser. Localhost means
HA's own host or container. Use HTTPS for untrusted networks; a private cluster
service or trusted LAN can use HTTP. Normal certificate verification stays on.

## Restricted operator

The current controller supports command operators with an ID, a SHA-256 digest
of a dedicated random token, explicit `device_ids`, and explicit `actions`.
This is distinct from device polling credentials and diagnostic-only operators.
The integration needs the token itself, not its hash.

Read the controller's [command operator guide](https://github.com/open-ott-play/ottplay-control-server/blob/main/docs/api.md)
and validate the changed private controller configuration before restarting it.
Keep the token outside Git. Add the same device IDs to the integration form.
Only select players you intend to expose to Home Assistant users and automations.

The exact action grants used by this release are documented with the implementation
in `REQUIRED_ACTIONS` in `custom_components/ottplay/const.py`. The list includes
read-only status/capabilities/inspection, channel selection, playback operations,
volume adjustment and the enumerated navigation keys. Do not grant screenshots, provider-secret
access, updates or device reboot merely to use media controls.

Current server policy reserves `/api/devices` for administrators. Consequently,
a restricted installation needs a deliberate configuration update when a new
player is registered. The normal administrator CLI (`ott devices`) remains the
source of player IDs. Changing a player's page runtime does not require changing
its registered ID or HA entity.

## Administrator discovery

Leave the player-ID field empty to discover the controller registry. This mode
requires `admin_token`. It discovers registrations rather than scanning your LAN.
Do not use a per-player token: those authorize the opposite direction of traffic.
Names can be edited in Home Assistant's entity/device settings without changing IDs.

## Sidebar panel and embedded player

The integration adds an **OTTPlay** sidebar panel. It lists the channels a
player reports and frames that player's own page, so viewing does not depend on
the television. Each framed instance is independent: it keeps its own device
identity, playlist and profile on the player origin, so it registers as its own
device on the controller and never mirrors the physical TV.

Two optional fields control this:

- **Player addresses** — one `player-id=https://host:port` pair per player, where
  `player-id` is the same ID used above. The address is the player's own origin,
  not the control server. Only HTTP(S) origins without credentials are accepted,
  and the value is stored without a trailing slash.
- **Playlist** — an HTTP(S) M3U URL used only when a player reports no channel
  catalogue of its own. Nothing in the playlist is proxied through Home
  Assistant; it supplies names and numbers for the channel list.

The panel shows the Home Assistant origin that must be allowed by the player.
Start the player with `--embed-ancestor <origin>` (repeat up to 8 times) so the
frame can load. A browser blocks a frame when the player does not allow that
origin; the panel reports this rather than guessing or widening the allowlist.
The order of the values does not matter: the player sends its readiness
announcement to each allowed origin and answers on the origin that asked.

Home Assistant does not send a `Content-Security-Policy`, so the integration
needs no permission to frame a player. Its `X-Frame-Options: SAMEORIGIN` header
controls who may frame Home Assistant; it does not restrict what Home Assistant
may frame.

An HTTPS Home Assistant page cannot frame an HTTP player, because the browser
blocks mixed content before the player receives a request. The panel detects
that case and explains it instead of showing an empty frame. Use HTTPS for both,
or open Home Assistant over HTTP on a trusted network.

Channel names and numbers come from the player-owned `epg_catalog` receipt, which
this release adds to the granted actions. The panel never receives the operator
token, a provider stream URL or a screenshot.

Because the framed instance is a separate player, it is connected on the
player's own page: the frame loads that instance's embed route, and its own
settings screen inside the frame takes the control-server address and token
once. That instance stores them in its own namespace and keeps its own profile,
so it does not change the television's settings. This is why the integration has
no credential relay and no "Connect" button: a token never travels through Home
Assistant's frontend.

## Troubleshooting

- **Cannot connect:** verify the URL from HA's network, its path prefix, DNS,
  certificate chain and firewall. A reverse proxy must pass Authorization headers.
- **Invalid authentication:** use a command operator for the configured IDs, or
  the administrator token for registry discovery. Reconfigure after rotating it.
- **Unavailable player:** start the player and enable its existing Remote control
  connection. A registry entry is not evidence the page is running.
- **Missing controls:** the integration only exposes supported actions. Update the
  player/controller together; do not substitute a guessed key for a missing API.
- **State unknown:** the player cannot currently provide a bound doctor observation.
  This is different from stopped, paused or offline.
- **Timeout after pressing a button:** do not blindly repeat it. It may already
  have been applied. Wait for the next state observation.
- **No current title or artwork:** the current protocol does not report these fields.
- **Blank or blocked frame:** start the player with `--embed-ancestor` set to the
  exact origin the panel prints. Mixed HTTP/HTTPS is refused by the browser.
- **Empty channel list:** the player reported no catalogue. Open the player once
  on its own address, grant `epg_catalog` to the operator token, or set a playlist.
- **First-run screen cannot find the control server:** the player looks for
  `_ottplay-ctrl._tcp` through the DNS search domains of the machine it runs on,
  and the pairing step additionally requires the player's own origin to be in the
  control server's `allowed_origins`. Discovery succeeding while pairing returns
  403 means the allowlist is missing that origin; see "Deploying the player
  itself".
- **Approving the pair:** the waiting screen shows the controller address and an
  eight-character code. Open that address and type the code; the page approves
  the one waiting player. It holds no credential, and it refuses a code that two
  players happen to show, so use `ott approve NAME CODE` in that case. A
  controller older than this page answers the address with `not found`, which is
  the sign to update it rather than to retry.

Removing the integration deletes its HA configuration and entities; it does not
unregister the player from the controller. Revoke its dedicated operator on the
controller separately if access is no longer needed.

## Deploying the player itself

The integration is only half of the system. It lists channels and frames a
player, but it does not ship one. The player is a separate application in the
`ottplay-foss` repository, built as its own container image and run as its own
workload next to Home Assistant.

This split is deliberate and cannot be collapsed into a single Home Assistant
package. An add-on, the only Home Assistant unit that can bundle a service and
run alongside Core, requires the Supervisor. This installation is Home Assistant
**Core** (no `hassio` component), so it has no add-on mechanism at all.

What each piece owns:

| Piece | Where it runs | What it owns |
| --- | --- | --- |
| `custom_components/ottplay` | Home Assistant config directory | Sidebar panel, WebSocket commands, catalogue reads, config entry |
| `ottplay-foss` image | Its own Deployment beside Home Assistant | Playback, per-instance profiles and storage, the `/embed/<instance>/` routes |
| `deploy/ottplay-player.yaml` or `deploy/docker-compose.yaml` | Applied by the operator | The player's own workload: Deployment/Service/Ingress, or one compose service |

Keeping them apart is what makes an instance independent: the player keeps its
own profile and storage namespace on the player origin, so a framed instance
registers as its own device instead of mirroring the television. Moving playback
into the Home Assistant process would give up that property.

### Keeping the two halves in step

Two values must agree, and both are validated rather than guessed:

1. **The player address** in the integration's *Player addresses* field must be
   the player's own origin, reachable from the browser that opens the panel.
2. **The allowance on the player** must list the exact origin that frames it,
   passed as one `--embed-ancestor` per origin. At most eight are accepted.

The panel prints the origin it needs. If the frame is blank while the player is
healthy, compare that line with the player's startup arguments first.

### Which installation shapes are supported

This is the same split Frigate uses: an integration plus a separately installed
engine. The difference is that Frigate also ships an add-on, and an add-on is the
only unit that can install a service from inside Home Assistant. That unit needs
the Supervisor.

| Home Assistant runs as | Integration | Player |
| --- | --- | --- |
| Home Assistant OS or Supervised | Marketplace or manual copy | Only through an add-on; none is published, so run it elsewhere on the LAN |
| Core in Docker | Marketplace, HACS custom repository, or unpack the release into `custom_components` | `deploy/docker-compose.yaml` next to the Home Assistant container |
| Core in Kubernetes | Same | `deploy/ottplay-player.yaml` |

There is no shape in which installing the integration also installs the player.
Publishing a real add-on would cover OS and Supervised users, but it would not
change the Docker or Kubernetes story, and it cannot work on Core at all. An
add-on also has to serve the player under Home Assistant's ingress path, and the
player loads its assets from absolute paths, so ingress needs base-path work
before it is honest to advertise.

### Reachability is a deployment decision

The player must be reachable from whatever address the browser used to open Home
Assistant. On a LAN-only installation this is satisfied by a name inside the
cluster's private DNS zone. Do not publish the player to public DNS to make it
reachable: that exposes playback and breaks the origin allowance, which is meant
to describe household origins only.
