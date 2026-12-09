/**
 * OTTPlay sidebar panel.
 *
 * One independent player instance per configured player, rendered in a frame.
 * The panel only ever exchanges catalogue metadata with Home Assistant: the
 * frame loads the player's own embed route and is configured in that player's
 * own settings screen, so its profile stays its own and no credential appears
 * in a URL, a log, or the parent document. The only bridge request the panel
 * sends is a channel selection.
 */

const PANEL = "ottplay-panel";
const BRIDGE_CHANNEL = "ottplay-embed";
const BRIDGE_VERSION = 1;
const REQUEST_TIMEOUT_MS = 5000;
const READY_TIMEOUT_MS = 15000;
const STORAGE_KEY = "ottplay:panel:last:";
const MAX_CHANNELS = 2000;

const STYLE = `
  /* Home Assistant's ha-panel-custom is height:auto, so a percentage height
     collapses to the content and squeezes the frame. Size against the viewport
     instead, minus the safe-area padding that HA adds around the panel. */
  :host{display:flex;flex-direction:column;box-sizing:border-box;height:100vh;height:calc(100dvh - var(--safe-area-inset-top,0px) - var(--safe-area-inset-bottom,0px));max-height:100%;min-height:0;background:var(--primary-background-color,#11191f);color:var(--primary-text-color,#e9eeef);font-family:var(--paper-font-body1_-_font-family,system-ui)}
  header{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:8px 12px;border-bottom:1px solid var(--divider-color,#2a343b)}
  h1{font-size:16px;margin:0;font-weight:600}
  .grow{flex:1}
  button{min-height:36px;padding:6px 12px;border-radius:7px;border:1px solid var(--divider-color,#44515a);background:var(--secondary-background-color,#202d35);color:inherit;font:inherit;cursor:pointer}
  button:disabled{opacity:.5;cursor:default}
  button:focus-visible,select:focus-visible,input:focus-visible,iframe:focus-visible{outline:2px solid var(--primary-color,#03a9f4);outline-offset:2px}
  select,input{min-height:34px;padding:4px 8px;border-radius:7px;border:1px solid var(--divider-color,#44515a);background:var(--card-background-color,#18242b);color:inherit;font:inherit}
  .body{display:flex;flex:1 1 0;min-width:0;min-height:0}
  aside{display:flex;flex-direction:column;width:290px;min-width:200px;max-width:44%;border-right:1px solid var(--divider-color,#2a343b);min-height:0}
  .search{padding:8px}
  .search input{width:100%;box-sizing:border-box}
  ol{list-style:none;margin:0;padding:0 0 12px;overflow:auto;min-height:0}
  li button{display:block;width:100%;text-align:left;border:0;border-radius:0;padding:8px 12px;background:none;min-height:40px}
  li button[aria-current="true"]{background:var(--secondary-background-color,#22313a);font-weight:600}
  li small{display:block;opacity:.7;font-size:11px}
  .stage{position:relative;flex:1 1 0;min-width:0;min-height:0;display:flex}
  iframe{border:0;display:block;width:100%;height:100%;min-height:0;flex:1 1 auto;background:#000}
  .placeholder{margin:auto;padding:24px;max-width:520px;text-align:center;line-height:1.5}
  .placeholder h2{font-size:17px;margin:0 0 8px}
  .hint{font-size:12px;opacity:.75;overflow-wrap:anywhere}
  .notice{padding:8px 12px;font-size:13px;line-height:1.4}
  [hidden]{display:none!important}
`;

class OttplayPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.shadowRoot.innerHTML =
      `<style>${STYLE}</style>` +
      `<header>` +
      `<button id="menu" aria-label="Open Home Assistant sidebar">☰</button>` +
      `<h1 id="title">OTTPlay</h1>` +
      `<label class="player-picker" hidden><span class="grow"></span>` +
      `<select id="player" aria-label="Player"></select></label>` +
      `<span class="grow"></span>` +
      `<button id="reload">Reload channels</button>` +
      `</header>` +
      `<div class="body">` +
      `<aside aria-label="Channels">` +
      `<div class="search"><input id="search" type="search" placeholder="Search channels" ` +
      `autocomplete="off" spellcheck="false" aria-label="Search channels"></div>` +
      `<p class="notice" id="notice" role="status">Loading…</p>` +
      `<ol id="channels"></ol>` +
      `</aside>` +
      `<section class="stage">` +
      `<div class="placeholder" id="placeholder">` +
      `<h2 id="placeholder-title">No player framed yet</h2>` +
      `<p id="placeholder-text">Add a player address in the integration options to frame it here.</p>` +
      `<p class="hint" id="origin-hint" hidden></p>` +
      `</div>` +
      `<iframe id="frame" title="OTTPlay channel player" hidden ` +
      `allow="autoplay; fullscreen; encrypted-media; picture-in-picture" ` +
      `sandbox="allow-scripts allow-same-origin allow-forms allow-popups" ` +
      `referrerpolicy="no-referrer"></iframe>` +
      `</section></div>`;

    this._players = [];
    this._channels = [];
    this._filtered = [];
    this._current = null;
    this._playerId = "";
    this._frameReady = false;
    this._frameUrl = "";
    this._queued = null;
    this._pending = new Map();
    this._sequence = 0;
    this._origin = "";
    this._started = false;
    this._loadToken = 0;
  }

  set panel(_config) {
    // panel_custom passes its bootstrap here; the panel only needs hass.
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (hass && first) this._start();
  }

  get hass() {
    return this._hass;
  }

  disconnectedCallback() {
    this._forgetFrame();
    if (this._onMessage) window.removeEventListener("message", this._onMessage);
    this._stopFit();
    this._started = false;
  }

  // --- height ------------------------------------------------------------

  /**
   * Pin the panel to the space between its own top edge and the bottom of the
   * window.
   *
   * Home Assistant wraps a custom panel in `ha-panel-custom`, which has an auto
   * height, so every percentage or viewport unit below it is measured against
   * the wrong box and the player collapses into a strip. The host's top edge is
   * set by the header, not by this element's own height, so measuring from the
   * window bottom down to that edge is stable and needs no cooperation from the
   * ancestors.
   */
  _fit() {
    const rect = this.getBoundingClientRect();
    if (!rect || rect.top < 0) return;
    const styles = window.getComputedStyle(document.documentElement);
    const inset = (name) => {
      const value = parseFloat(styles.getPropertyValue(name));
      return Number.isFinite(value) ? value : 0;
    };
    const bottom = inset("--safe-area-inset-bottom");
    const height = Math.max(240, Math.round(window.innerHeight - rect.top - bottom));
    if (height !== this._fitHeight) {
      this._fitHeight = height;
      this.style.height = height + "px";
    }
  }

  _startFit() {
    if (this._fitObserver) return;
    this._fit = this._fit.bind(this);
    window.addEventListener("resize", this._fit);
    window.addEventListener("orientationchange", this._fit);
    if (typeof ResizeObserver === "function" && document.body) {
      // The header can change height (drawer, mobile toolbar, zoom), which moves
      // this panel's top edge without a window resize event.
      this._fitObserver = new ResizeObserver(() => this._fit());
      this._fitObserver.observe(document.body);
    }
    this._fit();
    // Fonts and the toolbar settle a frame or two after first paint.
    requestAnimationFrame(() => {
      this._fit();
      setTimeout(() => this._fit(), 250);
    });
  }

  _stopFit() {
    if (this._fit) {
      window.removeEventListener("resize", this._fit);
      window.removeEventListener("orientationchange", this._fit);
    }
    if (this._fitObserver) {
      this._fitObserver.disconnect();
      this._fitObserver = null;
    }
    this._fitHeight = 0;
  }

  // --- start -------------------------------------------------------------

  _start() {
    if (this._started) return;
    this._started = true;
    this._startFit();
    const $ = (id) => this.shadowRoot.getElementById(id);
    $("menu").onclick = () =>
      this.dispatchEvent(
        new CustomEvent("hass-toggle-menu", { bubbles: true, composed: true })
      );
    $("reload").onclick = () => this._loadChannels(true);
    $("player").onchange = () => {
      this._playerId = $("player").value;
      this._loadChannels(true);
    };
    $("search").oninput = () => this._renderChannels();
    this._frame = $("frame");
    // Each load is a fresh document: nothing that the previous one announced
    // or was asked still applies.
    this._frame.onload = () => this._forgetFrame();
    this._onMessage = (event) => this._handleMessage(event);
    window.addEventListener("message", this._onMessage);
    this._loadPlayers();
  }

  async _loadPlayers() {
    try {
      const result = await this._hass.callWS({ type: "ottplay/players" });
      this._players = Array.isArray(result.players) ? result.players : [];
      this._origin = typeof result.required_origin === "string" ? result.required_origin : "";
    } catch (_error) {
      this._setNotice(
        "Home Assistant could not list the configured players. Check the integration.",
        true
      );
      return;
    }
    if (!this._players.length) {
      this._setNotice(
        "No player has an address configured. Add one in the integration options."
      );
      this._showPlaceholder(
        "No player framed yet",
        "Add a player address in the integration options to frame it here."
      );
      return;
    }
    this._playerId = this._players[0].id;
    if (this._players.length > 1) {
      const select = this.shadowRoot.getElementById("player");
      select.innerHTML = "";
      for (const player of this._players) {
        const option = document.createElement("option");
        option.value = player.id;
        option.textContent = player.title || player.instance;
        select.append(option);
      }
      select.value = this._playerId;
      select.parentElement.hidden = false;
    }
    this._loadChannels(true);
  }

  // --- channels ----------------------------------------------------------

  /** The configured embed address for a player, from the list the panel loaded. */
  _playerUrl(playerId) {
    const row = this._players.find((player) => player.id === playerId);
    return row && typeof row.url === "string" ? row.url : "";
  }

  async _loadChannels(reset) {
    const token = ++this._loadToken;
    const player = this._playerId;
    if (!player) return;
    this._setNotice("Loading channels…");
    let result;
    try {
      result = await this._hass.callWS({ type: "ottplay/catalog", player });
    } catch (error) {
      if (token !== this._loadToken) return;
      this._setNotice("Channels are unavailable: " + this._message(error), true);
      // A player that has never been configured cannot report a catalogue. Its
      // embed route is still the place to configure it, and the route was
      // validated when the entry was saved, so frame it and say why the list
      // is empty.
      this._channelsUrl = this._playerUrl(player);
      if (this._channelsUrl) {
        this._channels = [];
        this._renderChannels();
        this._showFrame();
        return;
      }
      this._showPlaceholder(
        "Player not browsable here",
        "The player reported no channel catalogue and has no address to frame."
      );
      return;
    }
    if (token !== this._loadToken) return;
    this._channels = Array.isArray(result.channels)
      ? result.channels.slice(0, MAX_CHANNELS)
      : [];
    this._channelsUrl = typeof result.url === "string" ? result.url : "";
    this._renderChannels();
    if (!this._channels.length) {
      // A freshly framed instance has no catalogue until it is configured on
      // its own profile. Frame it anyway, otherwise the only way to configure
      // it would be a separate browser tab and the panel could never be used.
      if (this._channelsUrl) {
        this._showFrame();
        this._setNotice("This player instance has no channels yet. Configure it here.");
        return;
      }
      this._setNotice("This player reported no channels.");
      this._showPlaceholder(
        "No channels",
        "The player has no catalogue and no address to frame."
      );
      return;
    }
    if (reset) {
      const saved = this._readSaved();
      const match = this._channels.find((row) => String(row.id) === saved);
      this._select(match || this._channels[0], false);
    } else {
      this._renderChannels();
    }
  }

  _renderChannels() {
    const query = this.shadowRoot.getElementById("search").value.trim().toLowerCase();
    this._filtered = query
      ? this._channels.filter(
          (row) =>
            String(row.name).toLowerCase().includes(query) ||
            String(row.id).toLowerCase().includes(query)
        )
      : this._channels;
    const list = this.shadowRoot.getElementById("channels");
    list.innerHTML = "";
    const fragment = document.createDocumentFragment();
    for (const row of this._filtered) {
      const item = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.id = String(row.id);
      button.setAttribute(
        "aria-current",
        this._current && String(this._current.id) === String(row.id) ? "true" : "false"
      );
      const name = document.createElement("span");
      name.textContent = `${row.number ? row.number + ". " : ""}${row.name}`;
      button.append(name);
      const meta = [row.group, row.archive_hours ? row.archive_hours + " h archive" : ""]
        .filter(Boolean)
        .join(" · ");
      if (meta) {
        const small = document.createElement("small");
        small.textContent = meta;
        button.append(small);
      }
      button.onclick = () => this._select(row, true);
      item.append(button);
      fragment.append(item);
    }
    list.append(fragment);
    const total = this._channels.length;
    this._setNotice(
      query
        ? `${this._filtered.length} of ${total} channels`
        : `${total} channel${total === 1 ? "" : "s"}`
    );
  }

  _select(row, request) {
    if (!row) return;
    this._current = row;
    this._renderChannels();
    try {
      localStorage.setItem(STORAGE_KEY + this._playerId, String(row.id));
    } catch (_error) {
      /* private browsing: the painless path is to keep the selection in memory */
    }
    this._showFrame();
    if (!this._frameReady) {
      // The frame announces ready once per load; the request is sent then.
      this._queued = request ? row : null;
      return;
    }
    if (request) this._play(row);
  }

  _play(row) {
    this._request("playChannel", { query: String(row.number || row.name) }).catch((error) => {
      this._setNotice("The player could not open this channel: " + this._message(error), true);
    });
  }

  _readSaved() {
    try {
      return localStorage.getItem(STORAGE_KEY + this._playerId) || "";
    } catch (_error) {
      return "";
    }
  }

  _showFrame() {
    const frame = this._frame;
    const placeholder = this.shadowRoot.getElementById("placeholder");
    if (!this._channelsUrl) {
      this._showPlaceholder(
        "Player not framed here",
        "This player has no address configured for the sidebar panel."
      );
      return;
    }
    // A mixed-content frame is blocked by the browser before the player ever
    // sees a request, so report it instead of showing an empty box.
    if (this._isMixedContent()) {
      this._showPlaceholder(
        "Player address blocked",
        "This Home Assistant page is served over HTTPS, so the browser refuses to " +
          "frame an HTTP player. Serve the player over HTTPS too, or open Home " +
          "Assistant over HTTP on a trusted network."
      );
      return;
    }
    // Switching players must load the new instance's route. Reusing the frame
    // would leave the old origin loaded while the panel validated against the
    // new one, so replies would be dropped and playback sent to the wrong frame.
    if (this._frameUrl !== this._channelsUrl) {
      this._forgetFrame();
      frame.src = this._channelsUrl;
      this._frameUrl = this._channelsUrl;
      this._setOriginHint();
    }
    frame.hidden = false;
    placeholder.hidden = true;
  }

  /** True when this page is HTTPS and the player is plain HTTP. */
  _isMixedContent() {
    let target;
    try {
      target = new URL(this._channelsUrl).protocol;
    } catch (_error) {
      return false;
    }
    const page = window.location && window.location.protocol;
    return page === "https:" && target === "http:";
  }

  /** Drop readiness and in-flight requests bound to the previous document. */
  _forgetFrame() {
    this._pending.forEach((entry) => {
      clearTimeout(entry.timer);
      entry.reject(new Error("The player frame was replaced"));
    });
    this._pending.clear();
    this._frameReady = false;
    this._queued = null;
  }

  _showPlaceholder(title, text) {
    const placeholder = this.shadowRoot.getElementById("placeholder");
    const heading = this.shadowRoot.getElementById("placeholder-title");
    if (heading && title) heading.textContent = title;
    placeholder.hidden = false;
    this.shadowRoot.getElementById("placeholder-text").textContent = text;
    this._frame.hidden = true;
    this._setOriginHint();
  }

  _setOriginHint() {
    const hint = this.shadowRoot.getElementById("origin-hint");
    const parts = [];
    // A mixed-content refusal is explained in the placeholder; repeating the
    // player address next to it would suggest the address is usable.
    if (this._channelsUrl && !this._isMixedContent()) {
      try {
        parts.push("Player address: " + new URL(this._channelsUrl).origin);
      } catch (_error) {
        parts.push("Player address: " + this._channelsUrl);
      }
    }
    if (this._origin) {
      parts.push(
        "Add this Home Assistant origin to the player's --embed-ancestor: " + this._origin
      );
    }
    hint.textContent = parts.join("\n");
    hint.hidden = parts.length === 0;
    hint.style.whiteSpace = "pre-line";
  }

  // --- bridge ------------------------------------------------------------

  _handleMessage(event) {
    if (!this._channelsUrl) return;
    let expected = "";
    try {
      expected = new URL(this._channelsUrl).origin;
    } catch (_error) {
      return;
    }
    // The instance route is what the frame loads, so the frame's own origin is
    // the only one that may speak. Nested frames cannot reach this listener.
    if (event.origin !== expected) return;
    if (!this._frame || event.source !== this._frame.contentWindow) return;
    const data = event.data;
    if (!data || typeof data !== "object" || data.channel !== BRIDGE_CHANNEL) return;
    if (data.v !== BRIDGE_VERSION) return;
    if (data.event === "ready") {
      this._frameReady = true;
      const queued = this._queued;
      this._queued = null;
      if (queued) this._play(queued);
      return;
    }
    if (data.event === "fullscreen") {
      this._toggleFullscreen();
      return;
    }
    if (data.channel !== BRIDGE_CHANNEL || typeof data.id !== "string") return;
    const entry = this._pending.get(data.id);
    if (!entry) return;
    this._pending.delete(data.id);
    clearTimeout(entry.timer);
    if (data.ok === true) entry.resolve(data.result);
    else {
      // Branch on the stable code; the player's message is a courtesy.
      const reason =
        typeof data.message === "string" && data.message
          ? data.message
          : String(data.error || "request failed");
      entry.reject(new Error(reason));
    }
  }

  _request(op, params) {
    if (!this._frameReady || !this._frame || !this._frame.contentWindow) {
      return Promise.reject(new Error("The player frame is not ready"));
    }
    let origin = "";
    try {
      origin = new URL(this._channelsUrl).origin;
    } catch (_error) {
      return Promise.reject(new Error("The player address is invalid"));
    }
    const id = "p" + ++this._sequence;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this._pending.delete(id);
        reject(new Error("The player did not answer in time"));
      }, REQUEST_TIMEOUT_MS);
      this._pending.set(id, { resolve, reject, timer });
      this._frame.contentWindow.postMessage(
        { channel: BRIDGE_CHANNEL, v: BRIDGE_VERSION, id, op, params: params || {} },
        origin
      );
    });
  }

  _toggleFullscreen() {
    const target = this.shadowRoot.getElementById("frame");
    if (!target) return;
    try {
      if (document.fullscreenElement) document.exitFullscreen();
      else if (target.requestFullscreen) target.requestFullscreen();
    } catch (_error) {
      /* the browser may refuse without a direct user gesture */
    }
  }

  _setNotice(text, error) {
    const notice = this.shadowRoot.getElementById("notice");
    notice.textContent = text;
    notice.style.color = error ? "var(--error-color,#ff9e9e)" : "";
  }

  _message(error) {
    if (error && typeof error.message === "string" && error.message) return error.message;
    if (error && typeof error.code === "string") return error.code;
    return "unknown error";
  }
}

if (!customElements.get(PANEL)) customElements.define(PANEL, OttplayPanel);
