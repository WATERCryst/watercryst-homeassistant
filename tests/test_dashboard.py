"""Native strategy registration and compatibility with HA dashboard storage."""

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import probatio as vol
import pytest
from homeassistant.components import frontend
from homeassistant.components.lovelace.const import STORAGE_DASHBOARD_CREATE_FIELDS
from homeassistant.components.lovelace.dashboard import (
    DashboardsCollection,
    LovelaceStorage,
)
from homeassistant.exceptions import HomeAssistantError

from custom_components.watercryst.api import get_async_client
from custom_components.watercryst.dashboard import MODULE_URL, async_attach_dashboard


async def test_http_client(hass, monkeypatch):
    monkeypatch.setenv("NO_PROXY", "*")
    monkeypatch.setenv("no_proxy", "*")
    client = get_async_client(hass)
    assert get_async_client(hass) is client
    assert not client.follow_redirects
    assert client.headers["accept-encoding"] == "identity"


async def test_shared_module_and_reload(hass):
    """Only the last unload removes the module. The HTTP route survives."""
    hass.config.components.add("frontend")
    changes = Mock()
    manager = frontend.UrlManager(changes, ["/other.js"])
    hass.data[frontend.DATA_EXTRA_MODULE_URL] = manager
    a, b = Mock(entry_id="a"), Mock(entry_id="b")
    http = Mock(async_register_static_paths=AsyncMock())
    with patch.object(hass, "http", http, create=True):
        await asyncio.gather(
            async_attach_dashboard(hass, a), async_attach_dashboard(hass, b)
        )
        changes.assert_called_once_with("added", MODULE_URL)
        assert manager.urls == {"/other.js", MODULE_URL}
        assert not frontend.async_panel_exists(hass, "watercryst-setup")
        a.async_on_unload.call_args.args[0]()
        assert MODULE_URL in manager.urls
        b.async_on_unload.call_args.args[0]()
        assert manager.urls == {"/other.js"}
        changes.assert_called_with("removed", MODULE_URL)
        await async_attach_dashboard(hass, a)
        assert MODULE_URL in manager.urls
        http.async_register_static_paths.assert_awaited_once()
        route = http.async_register_static_paths.await_args.args[0][0]
        assert MODULE_URL.split("?")[0] == route.url_path
        assert Path(route.path).name == "strategy.js"
        a.async_on_unload.call_args.args[0]()
        assert manager.urls == {"/other.js"}


async def test_headless(hass):
    with patch("custom_components.watercryst.dashboard._assets") as assets:
        await async_attach_dashboard(hass, Mock())
        assets.assert_not_called()


async def test_optional_asset_failure(hass):
    hass.config.components.add("frontend")
    entry = Mock()
    with patch(
        "custom_components.watercryst.dashboard._assets", side_effect=RuntimeError
    ):
        await async_attach_dashboard(hass, entry)
    entry.async_on_unload.assert_not_called()


def test_versioned_module():
    root = Path("custom_components/watercryst")
    manifest = json.loads((root / "manifest.json").read_text())
    assert MODULE_URL == f"/watercryst-assets/strategy.js?v={manifest['version']}"
    assert "panel_custom" not in manifest["after_dependencies"]


async def test_storage_contract(hass):
    path = "dashboard-biocat"
    data = vol.Schema(STORAGE_DASHBOARD_CREATE_FIELDS)(
        {
            "url_path": path,
            "title": "BIOCAT",
            "icon": "mdi:water",
            "show_in_sidebar": True,
            "require_admin": True,
            "mode": "storage",
        }
    )
    collection = DashboardsCollection(hass)
    await collection.async_load()
    item = await collection.async_create_item(data)
    assert item["url_path"] == path
    store = LovelaceStorage(hass, item)
    config = {"title": "BIOCAT", "views": [{"title": "Test", "cards": []}]}
    await store.async_save(config)
    assert await store.async_load(False) == config
    frontend.async_register_built_in_panel(hass, path)
    with pytest.raises(HomeAssistantError):
        await collection.async_create_item(data)


async def test_dashboard_ws(hass, hass_ws_client):
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "lovelace", {})
    client = await hass_ws_client()
    path = "dashboard-biocat"
    config = {"title": "BIOCAT", "views": [{"title": "Test", "cards": []}]}
    for msg in [
        {
            "type": "lovelace/dashboards/create",
            "url_path": path,
            "title": "BIOCAT",
            "icon": "mdi:water",
            "show_in_sidebar": True,
            "require_admin": True,
            "mode": "storage",
        },
        {"type": "lovelace/config/save", "url_path": path, "config": config},
        {"type": "lovelace/config", "url_path": path},
    ]:
        await client.send_json_auto_id(msg)
        response = await client.receive_json()
        assert response["success"], response
        if msg["type"].endswith("create"):
            assert response["result"]["url_path"] == path
    assert response["result"] == config


async def test_native_strategy_storage(hass, hass_ws_client):
    """A user-created dashboard needs no extra stored Lovelace resource."""
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "lovelace", {})
    client = await hass_ws_client()

    async def ask(msg):
        await client.send_json_auto_id(msg)
        done = await client.receive_json()
        assert done["success"], done
        return done["result"]

    assert (await ask({"type": "lovelace/info"}))["resource_mode"] == "storage"
    assert await ask({"type": "lovelace/resources"}) == []
    path = "dashboard-biocat"
    config = {"strategy": {"type": "custom:watercryst"}}
    await ask(
        {
            "type": "lovelace/dashboards/create",
            "url_path": path,
            "title": "BIOCAT",
            "icon": "mdi:water",
            "show_in_sidebar": True,
            "require_admin": False,
            "mode": "storage",
        }
    )
    await ask({"type": "lovelace/config/save", "url_path": path, "config": config})
    assert await ask({"type": "lovelace/config", "url_path": path}) == config
    assert await ask({"type": "lovelace/resources"}) == []
