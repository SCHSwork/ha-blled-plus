// The "BLLED Plus" sidebar tab: the controller's own pages, passed through Home Assistant.
// Home Assistant hands out a session link per controller (administrators only); the pages run
// in a sandbox so they can't touch Home Assistant's login or the page around them.

const SANDBOX = "allow-scripts allow-forms allow-modals allow-downloads allow-popups";
const REFRESH_AFTER_MS = 90 * 60 * 1000; // links stop working after 2 hours unused

class BlledPlusPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._controllers = null;
    this._selected = null;
    this._error = null;
    this._loadedAt = 0;
    this._loading = false;
    this._onVisible = () => {
      if (document.visibilityState === "visible" && Date.now() - this._loadedAt > REFRESH_AFTER_MS) this._load();
    };
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (this._menu) this._menu.hass = hass;
    if (first) {
      this._render();
      this._load();
    }
  }

  set narrow(narrow) {
    this._narrow = narrow;
    if (this._menu) this._menu.narrow = narrow;
  }

  set panel(panel) {
    this._panel = panel;
  }

  connectedCallback() {
    document.addEventListener("visibilitychange", this._onVisible);
    // Back on the tab after a while: fresh links
    if (this._hass && Date.now() - this._loadedAt > REFRESH_AFTER_MS) this._load();
  }

  disconnectedCallback() {
    document.removeEventListener("visibilitychange", this._onVisible);
  }

  async _load() {
    if (this._loading || !this._hass) return;
    this._loading = true;
    try {
      const res = await this._hass.callWS({ type: "blled_plus/panel_sessions" });
      this._controllers = res.controllers || [];
      this._error = null;
      this._loadedAt = Date.now();
      if (!this._controllers.some((c) => c.entry_id === this._selected)) {
        this._selected = this._controllers.length ? this._controllers[0].entry_id : null;
      }
    } catch (err) {
      this._error = (err && err.message) || "Couldn't load the controllers.";
    }
    this._loading = false;
    this._render();
  }

  _current() {
    return (this._controllers || []).find((c) => c.entry_id === this._selected) || null;
  }

  _render() {
    const root = this.shadowRoot;
    if (!root.querySelector(".toolbar")) {
      root.innerHTML = `
        <style>
          :host { display: flex; flex-direction: column; height: 100%; background: var(--primary-background-color); }
          .toolbar {
            display: flex; align-items: center; gap: 8px; height: var(--header-height, 56px); padding: 0 12px;
            box-sizing: border-box; flex: none;
            background: var(--app-header-background-color, var(--primary-color));
            color: var(--app-header-text-color, var(--text-primary-color, #fff));
            border-bottom: var(--app-header-border-bottom, none);
            font-family: var(--paper-font-body1_-_font-family, inherit);
          }
          .title { font-size: 20px; font-weight: 400; flex: 1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
          select {
            background: transparent; color: inherit; border: 1px solid currentColor; border-radius: 6px;
            padding: 4px 8px; font: inherit; max-width: 45vw;
          }
          select option { color: var(--primary-text-color); background: var(--card-background-color, #fff); }
          a.btn { color: inherit; text-decoration: none; padding: 6px 8px; border-radius: 6px; font-size: 14px; white-space: nowrap; }
          a.btn:hover { background: rgba(255, 255, 255, 0.15); }
          .body { flex: 1; position: relative; min-height: 0; }
          iframe { position: absolute; inset: 0; width: 100%; height: 100%; border: 0; background: var(--primary-background-color); }
          .msg {
            max-width: 520px; margin: 48px auto; padding: 20px 24px; border-radius: 12px; line-height: 1.5;
            background: var(--card-background-color, #fff); color: var(--primary-text-color);
            box-shadow: var(--ha-card-box-shadow, 0 2px 4px rgba(0, 0, 0, 0.15));
          }
          .msg h2 { margin: 0 0 8px; font-size: 18px; font-weight: 500; }
          .msg p { margin: 0 0 8px; color: var(--secondary-text-color); }
        </style>
        <div class="toolbar">
          <ha-menu-button></ha-menu-button>
          <div class="title">BLLED Plus</div>
          <select hidden></select>
          <a class="btn" id="newtab" target="_blank" rel="noopener noreferrer" hidden>Open in new tab</a>
        </div>
        <div class="body"></div>`;
      this._menu = root.querySelector("ha-menu-button");
      this._menu.hass = this._hass;
      this._menu.narrow = this._narrow;
      root.querySelector("select").addEventListener("change", (e) => {
        this._selected = e.target.value;
        this._render();
      });
    }

    const select = root.querySelector("select");
    const newtab = root.querySelector("#newtab");
    const body = root.querySelector(".body");
    const list = this._controllers || [];

    select.hidden = list.length < 2;
    select.innerHTML = "";
    for (const c of list) {
      const o = document.createElement("option");
      o.value = c.entry_id;
      o.textContent = c.title;
      o.selected = c.entry_id === this._selected;
      select.appendChild(o);
    }

    const c = this._current();
    newtab.hidden = !(c && c.url);
    if (c && c.url) newtab.href = c.url;

    if (this._error) return this._message("Couldn't open BLLED Plus", this._error);
    if (this._controllers === null) return this._message("", "Loading…");
    if (!c) return this._message("No controllers", "Add a BLLED Plus controller in Settings → Devices & services first.");
    if (!c.supported) {
      return this._message(
        "Update this controller first",
        `This tab needs BLLED Plus ${c.min_fw} or newer on the controller, and ${c.title} is on ${c.fw || "an older version"}. ` +
          "Update it from Settings → Updates (or the controller's own update page), then open this tab again."
      );
    }

    let frame = body.querySelector("iframe");
    if (!frame) {
      body.innerHTML = "";
      frame = document.createElement("iframe");
      frame.setAttribute("sandbox", SANDBOX);
      frame.setAttribute("referrerpolicy", "no-referrer");
      frame.title = "BLLED Plus";
      body.appendChild(frame);
    }
    if (frame.dataset.url !== c.url) {
      frame.dataset.url = c.url;
      frame.src = c.url;
    }
  }

  _message(title, text) {
    const body = this.shadowRoot.querySelector(".body");
    body.innerHTML = "";
    const box = document.createElement("div");
    box.className = "msg";
    if (title) {
      const h = document.createElement("h2");
      h.textContent = title;
      box.appendChild(h);
    }
    const p = document.createElement("p");
    p.textContent = text;
    box.appendChild(p);
    body.appendChild(box);
  }
}

if (!customElements.get("blled-plus-panel")) customElements.define("blled-plus-panel", BlledPlusPanel);
