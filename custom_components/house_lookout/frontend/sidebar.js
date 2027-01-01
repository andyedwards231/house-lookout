// House Lookout: hides Home Assistant's own sidebar while this page is open, with Home Assistant's kiosk mode.
// That lasts only until the page closes, and nothing about it is saved.

let wanted = false; // Kept from one visit to the next, so the sidebar doesn't show for a moment each time.

export class Sidebar {
  constructor(page, home = globalThis.window) {
    this.page = page;
    this.home = home;
    this.hidden = false; // Whether this page hid it. What anything else hid stays as it is.
  }

  /** Call when the page opens, and when Home Assistant or Lookout says something new. */
  update(hass, data) {
    if (data) wanted = Boolean(data.hide_sidebar);
    if (!hass || !this.page.isConnected) return;
    if (!wanted) { this.close(); return; }
    // Home Assistant's phone apps can have a sidebar of their own, which this can't hide.
    if (!this.hidden && !hass.kioskMode && !hass.auth?.external?.config?.hasSidebar) {
      this.hidden = true;
      this._fresh = true;
      this._say(true);
    } else if (this._fresh && hass.kioskMode) {
      this._fresh = false;
      this.shut(hass); // It may have been left open on an earlier visit.
    }
  }

  /** Close the sidebar if the menu button opened it. Before it's hidden, this would change how it's docked. */
  shut(hass) {
    if (this.hidden && hass?.kioskMode) this.page.dispatchEvent(new CustomEvent("hass-toggle-menu", { bubbles: true, composed: true, detail: { open: false } }));
  }

  /** Put it back. */
  close() {
    if (!this.hidden) return;
    this.hidden = false;
    this._say(false);
  }

  _say(enable) { this.home.dispatchEvent(new CustomEvent("hass-kiosk-mode", { detail: { enable } })); }
}
