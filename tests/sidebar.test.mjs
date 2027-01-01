// Hiding Home Assistant's sidebar: for whom, for how long, and never changing what someone chose for it.
import assert from "node:assert/strict";
import test from "node:test";
import { Sidebar } from "../custom_components/house_lookout/frontend/sidebar.js";

/** As much of Home Assistant as matters here. A page hears about a change a moment after it's made. */
function home({ docked = "docked", kioskMode = false, external = null } = {}) {
  const window = new EventTarget();
  const it = { hass: { dockedSidebar: docked, kioskMode, auth: { external } }, open: false, said: [], window };
  window.addEventListener("hass-kiosk-mode", ({ detail }) => { it.said.push(detail.enable); it.hass = { ...it.hass, kioskMode: detail.enable }; });
  it.visit = () => {
    const page = new EventTarget();
    page.isConnected = true;
    page.addEventListener("hass-toggle-menu", ({ detail }) => {
      if (it.hass.kioskMode) it.open = detail?.open ?? !it.open;
      else it.hass = { ...it.hass, dockedSidebar: detail?.open ? "docked" : "auto" };
    });
    const sidebar = new Sidebar(page, window);
    const tell = (data) => { sidebar.update(it.hass, data); sidebar.update(it.hass, data); };
    const leave = () => { page.isConnected = false; sidebar.close(); };
    return { page, sidebar, tell, leave };
  };
  return it;
}
const HIDE = { hide_sidebar: true };
const SHOW = { hide_sidebar: false };

test("it's hidden while the page is open, and comes back after", () => {
  const ha = home();
  const { tell, leave, sidebar } = ha.visit();
  tell(HIDE);
  tell(HIDE);
  assert.ok(ha.hass.kioskMode && sidebar.hidden);
  leave();
  leave();
  assert.deepEqual(ha.said, [true, false]);
  assert.equal(ha.hass.dockedSidebar, "docked", "what someone chose for it stays");
});

test("it stays for everyone else, and for a page that is older or hasn't heard yet", () => {
  for (const data of [SHOW, {}]) {
    const ha = home();
    const { tell, leave } = ha.visit();
    tell(data);
    tell(null);
    leave();
    assert.deepEqual(ha.said, []);
  }
});

test("it changes at once when the setting does", () => {
  const ha = home();
  const { tell, sidebar } = ha.visit();
  for (const data of [SHOW, HIDE, SHOW, HIDE]) { tell(data); assert.equal(ha.hass.kioskMode, data.hide_sidebar); assert.equal(sidebar.hidden, data.hide_sidebar); }
});

test("the next visit hides it without waiting to hear", () => {
  const ha = home();
  const first = ha.visit();
  first.tell(HIDE);
  first.leave();
  const second = ha.visit();
  second.tell(null);
  assert.ok(ha.hass.kioskMode);
  second.tell(SHOW);
  assert.ok(!ha.hass.kioskMode);
});

test("one left open by the menu button is closed on the next visit, and when going somewhere else", () => {
  const ha = home();
  const first = ha.visit();
  first.tell(HIDE);
  ha.open = true;
  first.leave();
  const second = ha.visit();
  second.tell(HIDE);
  assert.ok(!ha.open);
  ha.open = true;
  second.tell(HIDE);
  assert.ok(ha.open, "it isn't closed while someone is using it");
  second.sidebar.shut(ha.hass);
  assert.ok(!ha.open);
  second.leave();
  second.sidebar.shut(ha.hass);
  assert.equal(ha.hass.dockedSidebar, "docked");
});

test("kiosk mode that something else turned on is left alone, and so is a phone app's own sidebar", () => {
  for (const options of [{ kioskMode: true }, { external: { config: { hasSidebar: true } } }]) {
    const ha = home(options);
    const { tell, leave, sidebar } = ha.visit();
    tell(HIDE);
    leave();
    assert.deepEqual(ha.said, []);
    assert.ok(!sidebar.hidden);
  }
});

test("a page that isn't on screen does nothing", () => {
  const ha = home();
  const { page, tell } = ha.visit();
  page.isConnected = false;
  tell(HIDE);
  assert.deepEqual(ha.said, []);
});
