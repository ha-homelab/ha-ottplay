# Changelog

## [0.1.3] - Unreleased

### Changed

- ci: render the toolkit pin at f10f62fe (#133)
- chore(deps): update github actions and reusable workflows (#129)
- ci: render the toolkit pin at e8b0536b (#130)

### Upgrade

TODO(release-owner)

### Security

TODO(release-owner)

## [Unreleased]

### Viewing surface

- Add an **OTTPlay** sidebar panel that lists a player's channels and frames that player's own `/embed/<instance>/` page, so viewing no longer depends on the television. Each framed instance is independent: it keeps its own storage namespace, device identity and profile on the player origin, so it registers as its own device instead of mirroring the TV.
- Add two optional configuration fields. **Player addresses** maps each player ID to the player's own HTTP(S) origin; **playlist** is an optional M3U URL used only when a player reports no channel catalogue. Both are validated before an entry is created and stored in a canonical form.
- Size the panel from the window when the hosting element has no height. Home Assistant
  wraps a custom panel in a container whose height follows its content, so the player frame
  collapsed into a strip on a real installation even though the stylesheet asked for the
  viewport. The panel now measures the space between its own top edge and the bottom of the
  window, re-measuring on resize, rotation and header changes.
- Serve the panel module under a version query. A reverse proxy in front of Home Assistant may
  cache the asset by URL, which kept a stale panel in browsers after an upgrade.
- Frame a player even when it has no catalogue yet. A freshly framed instance has never been
  configured on its own profile, so it reports no channels and the previous build replaced the
  frame with a placeholder. That left no way to configure the instance from Home Assistant, and
  a catalogue error hid the player the same way. The panel now frames the validated embed
  address in both cases and explains why the list is empty.
- Add the `ottplay/players`, `ottplay/catalog`, `ottplay/search` and `ottplay/panel_config` WebSocket commands. They return catalogue metadata and the embed URL only; the operator token, provider stream URLs and screenshots never reach the browser.
- Add read-only channel browsing from the player's `epg_catalog` receipt, with a bounded M3U fallback parsed inside Home Assistant. A configured playlist supplies names and numbers; its stream URLs are never proxied or returned.
- Report the exact Home Assistant origin the player must allow through `--embed-ancestor`. Framing fails closed when the player does not allow that origin, and an HTTPS Home Assistant page will not frame an HTTP player.
- Reload the frame when the selected player changes, so replies and playback always belong to the instance on screen. A refusal from the player keeps its stable code and now also carries the player's own reason, which the panel shows.

### Compatibility

- `epg_catalog` is added to the documented action grants. A scoped operator token needs that grant for channel lists; administrator tokens already have it. A token without it still works for control and shows an empty channel list.
- No entity IDs, dashboards or existing entries change. The panel appears after a Home Assistant restart, and one entry unloading no longer removes the sidebar while another entry is still loaded.

## [0.1.2] - 2026-11-30

### Changed

- keep local instruction files out of git.
- add a navigation index for docs/.
- isolate every auto-merge base edit (#44).
- preserve merge identity and withdrawn auto-merge requests (#42).
- complete reviewed dependency approval and merge wiring (#39).
- use the shared CI regeneration guide (#37).
- skip heavy validation for documentation-only changes (#36).
- Complete dependency update migration to Renovate (#35).
- recheck automatic publication source (#34).
- reconcile lost creation responses (#33).

### Upgrade

Install the updated integration through HACS or replace only
`custom_components/ottplay` with the manual release archive, then restart Home
Assistant Core. Start each player with `--embed-ancestor <origin>` using the
origin the panel prints. No new credentials are stored in Home Assistant.
Existing entries, entity IDs and dashboards need no
reconfiguration. A configuration-entry reload alone does not load changed Python
modules. Back up the installed integration before updating.

### Security

The existing controller URL, scoped operator token and command restrictions are
unchanged. Authentication failures still require reauthentication; a successful
read from one player cannot clear a server-wide failure. No new credentials or
permissions are required.

## [0.1.1]

- Keep the last observed player state while confirming volume, playback and remote commands, avoiding false `unavailable` transitions and disappearing dashboard cards.
- Refresh the affected player directly after commands, outside its command lock, without waiting for the fleet poll. Discard older overlapping observations and cancel pending reads during shutdown.
- Continue reporting genuine observation failures as unavailable; command acknowledgements never fabricate playback state, and uncertain commands are never replayed.

### Upgrade

Install the updated integration through HACS or replace only
`custom_components/ottplay` with the manual release archive, then restart Home
Assistant Core. Existing entries, entity IDs and dashboards need no
reconfiguration. A configuration-entry reload alone does not load changed Python
modules. Back up the installed integration before updating.

### Security

The existing controller URL, scoped operator token and command restrictions are
unchanged. Authentication failures still require reauthentication; a successful
read from one player cannot clear a server-wide failure. No new credentials or
permissions are required.

## [0.1.0]

### Fuzz validation

- Add bounded public-RC fuzzing of production input boundaries, committed seeds, regression checks and source-bound campaign evidence. Beta and ordinary CI events do not run timed mutation.
- Reuse pure URL/numeric admission helpers in the live client and fuzz harness; reject oversized integer values without a float-conversion overflow.

Initial custom Home Assistant integration for registered OTTPlay players.

- Native media-player and remote entities using the existing controller API.
- Restricted operator configuration or administrator registry discovery.
- Runtime-bound playback observations, capability-aware controls, UI setup and reconfiguration.
- English and Russian documentation and translations, redacted diagnostics.
- Pinned dependencies, shared CI, HA validation and versioned release packages.

A current programme title and artwork are not available in the controller's
status contract. Hardware power control is outside this integration's scope.

### Upgrade

This is the initial integration release for Home Assistant 2026.10 or newer.
Add this repository to HACS as an integration, enable beta releases and install
the chosen candidate, then restart Home Assistant and add OTTPlay in Devices &
services. HACS uses `ottplay.zip`; manual installation uses `ha-ottplay.zip` and
its `custom_components/ottplay` directory. Configure the existing OTTPlay
Control Server and verify the discovered entities before using automations.
Back up any development installation and its configuration before replacing it.

### Security

Use a dedicated operator token scoped to the intended device IDs and commands;
administrator credentials are needed only for automatic registry discovery.
Keep credentials out of logs and shared diagnostics. Use HTTPS outside a trusted
local network and keep certificate verification enabled. A successful command
acknowledgement does not prove playback, picture or sound; physical power control
is not provided by this integration.
