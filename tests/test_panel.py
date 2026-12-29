"""The sidebar page, its files and its messages, over a real websocket."""

from copy import deepcopy

import pytest
from homeassistant import config_entries
from homeassistant.components.frontend import DATA_PANELS
from homeassistant.data_entry_flow import FlowResultType

from custom_components.house_lookout.const import DOMAIN

from .test_layout import settle


async def subscribe(client):
    await client.send_json_auto_id({"type": "house_lookout/subscribe"})
    assert (await client.receive_json())["success"]
    return (await client.receive_json())["event"]


async def ask(client, **message):
    await client.send_json_auto_id(message)
    return await client.receive_json()


async def test_set_up_from_the_screen_once(hass, house):
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert flow["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY and result["title"] == "House Lookout"
    await hass.async_block_till_done()
    assert "house-lookout" in hass.data[DATA_PANELS]
    again = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert again["type"] is FlowResultType.ABORT


async def test_sidebar_and_files(hass, house, hass_client_no_auth):
    await house.start()
    panel = hass.data[DATA_PANELS]["house-lookout"]
    assert (panel.sidebar_title, panel.sidebar_icon) == ("Lookout", "mdi:shield-home")
    assert panel.require_admin is False
    custom = panel.config["_panel_custom"]
    assert custom["name"] == "house-lookout-page"
    client = await hass_client_no_auth()
    folder = custom["module_url"].rsplit("/", 1)[0]
    for name in ("panel.js", "logic.js", "views.js", "edit.js", "style.js", "figtree.woff2"):
        assert (await client.get(f"{folder}/{name}")).status == 200, name
    assert "house-lookout-page" in await (await client.get(custom["module_url"])).text()


async def test_unload_reload_and_remove(hass, house, hass_ws_client, hass_storage):
    await house.start()
    client = await hass_ws_client()
    await subscribe(client)
    entry_id = house.entry.entry_id
    assert await hass.config_entries.async_unload(entry_id)
    assert "house-lookout" in hass.data[DATA_PANELS]  # So a reload does not move the tablet.
    assert (await client.receive_json())["event"] is None  # Open pages know to come back.
    refused = await ask(client, type="house_lookout/subscribe")
    assert refused["error"]["code"] == "not_ready"
    assert await hass.config_entries.async_setup(entry_id)
    assert "house-lookout" in hass.data[DATA_PANELS]
    assert (await subscribe(client))["revision"] == 1
    disable = config_entries.ConfigEntryDisabler.USER
    await hass.config_entries.async_set_disabled_by(entry_id, disable)
    assert "house-lookout" not in hass.data[DATA_PANELS]
    await hass.config_entries.async_set_disabled_by(entry_id, None)
    assert "house-lookout" in hass.data[DATA_PANELS]
    await hass.config_entries.async_remove(entry_id)
    assert "house_lookout.layout" not in hass_storage
    assert "house-lookout" not in hass.data[DATA_PANELS]


async def test_the_tablet_account_can_look_but_not_edit(
    hass, house, hass_ws_client, hass_read_only_access_token
):
    await house.start()
    client = await hass_ws_client(access_token=hass_read_only_access_token)
    event = await subscribe(client)
    assert event["layout"]["rooms"] and "problems" not in event
    layout = house.panel.edit()["layout"]
    for message in (
        {"type": "house_lookout/edit"},
        {"type": "house_lookout/save", "revision": 1, "layout": layout},
    ):
        answer = await ask(client, **message)
        assert not answer["success"] and answer["error"]["code"] == "unauthorized"
    assert house.panel.revision == 1


async def test_admin_edit_save_and_conflict(hass, house, hass_ws_client):
    await house.start()
    client, other = await hass_ws_client(), await hass_ws_client()
    seen = await subscribe(other)
    assert seen["problems"] == 0 and len(seen["version"]) == 12
    editor = (await ask(client, type="house_lookout/edit"))["result"]
    layout = editor["layout"]
    layout["rooms"][0]["name"] = "Lounge"
    save = {"type": "house_lookout/save", "revision": editor["revision"], "layout": layout}
    assert (await ask(client, **save))["result"] == {"revision": 2}
    fresh = (await other.receive_json())["event"]
    assert fresh["revision"] == 2 and fresh["layout"]["rooms"][0]["name"] == "Lounge"
    assert (await ask(client, **save))["error"]["code"] == "conflict"
    layout["theme"] = "pink"
    bad = await ask(client, **{**save, "revision": 2})
    assert bad["error"]["code"] == "invalid"
    assert not (await ask(client, type="house_lookout/save", revision="2", layout=[]))["success"]


async def test_changes_are_pushed(hass, house, hass_ws_client):
    await house.start()
    client = await hass_ws_client()
    await subscribe(client)
    house.add("light.brand_new", "off", "living_room")
    await settle(hass)
    pushed = (await client.receive_json())["event"]
    assert "light.brand_new" in str(pushed["layout"]["rooms"][0])
    house.entities.async_update_entity("light.brand_new", new_entity_id="light.newer")
    hass.states.async_set("light.newer", "off")
    await settle(hass)
    assert "light.newer" in str((await client.receive_json())["event"])
    # A change that makes no difference to a page is not sent.
    house.add("sensor.unrelated", "1")
    await settle(hass)
    await client.send_json_auto_id({"type": "ping"})
    assert (await client.receive_json())["type"] == "pong"


async def test_closing_a_page_stops_its_updates(hass, house, hass_ws_client):
    await house.start()
    client = await hass_ws_client()
    await subscribe(client)
    assert len(house.panel._listeners) == 1
    await client.close()
    await hass.async_block_till_done()
    assert house.panel._listeners == []


@pytest.mark.parametrize("command", ["edit", "save", "subscribe"])
async def test_there_are_no_control_commands(hass, house, command):
    await house.start()
    # The house pages' own commands. The security ones have another part in their names.
    names = {name for name in hass.data["websocket_api"] if name.startswith("house_lookout/")}
    names = {name for name in names if name.count("/") == 1}
    assert f"house_lookout/{command}" in names and len(names) == 3


async def test_an_automatic_light_stays_off_once_removed(hass, house):
    """New lights appear by themselves, but one taken off in Edit must not come back."""
    room = next(r for r in (await house.start()).edit()["layout"]["rooms"] if r["area_id"])
    house.add("light.brand_new", area=room["area_id"])

    async def shown():
        await settle(hass)
        return {c["entity"] for c in house.room(room["id"])["controls"]}

    assert "light.brand_new" in await shown()
    editor = house.panel.edit()
    layout = deepcopy(editor["layout"])
    for each in layout["rooms"]:
        for control in list(each["controls"]):
            if control["ref"]["entity_id"] == "light.brand_new":
                each["controls"].remove(control)
                layout["removed"].append(control["ref"])
    await house.panel.async_save(editor["revision"], layout)
    assert "light.brand_new" not in await shown()
    assert await hass.config_entries.async_reload(house.entry.entry_id)
    assert "light.brand_new" not in await shown()
    house.entities.async_update_entity("light.brand_new", new_entity_id="light.renamed")
    hass.states.async_set("light.renamed", "on")
    assert not {"light.brand_new", "light.renamed"} & await shown()
