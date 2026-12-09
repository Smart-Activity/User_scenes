"""Smart Activity User Scenes integration lifecycle."""

from homeassistant.const import Platform

from .actions import SCHEMAS, register_actions
from .const import DOMAIN
from .manager import SceneManager, scene_error, scene_store

_PLATFORMS = [Platform.SCENE]


async def async_setup_entry(hass, entry):
    """Load persistent scenes before exposing actions."""
    manager = entry.runtime_data = SceneManager(hass, entry)
    await manager.load()
    await hass.config_entries.async_forward_entry_setups(entry, _PLATFORMS)
    if manager.platform is None:
        raise scene_error("entity_unavailable")
    manager.ready = True
    register_actions(hass, manager)
    return True


async def async_unload_entry(hass, entry):
    """Stop actions and drain mutations before unloading the scene platform."""
    manager = entry.runtime_data
    manager.ready = False
    async with manager.lock:
        if not await hass.config_entries.async_unload_platforms(entry, _PLATFORMS):
            manager.ready = True
            return False
        for service in SCHEMAS:
            hass.services.async_remove(DOMAIN, service)
    return True


async def async_remove_entry(hass, entry):
    """Remove saved scenes when the administrator removes the integration."""
    await scene_store(hass, entry.entry_id).async_remove()
