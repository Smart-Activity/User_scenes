"""Expose saved snapshots as native Home Assistant scene entities."""

from homeassistant.components.scene import BaseScene
from homeassistant.helpers.entity_platform import async_get_current_platform

from .const import DOMAIN
from .manager import scene_error


async def async_setup_entry(hass, entry, async_add_entities):
    """Populate the config entry's scene platform."""
    manager = entry.runtime_data
    manager.platform = async_get_current_platform()
    records = {record.unique_id for record in manager.records.values()}
    # A shutdown between the durable delete and registry cleanup can leave an orphan.
    for registered in list(manager.registry.entities.values()):
        if (
            registered.config_entry_id == entry.entry_id
            and registered.domain == "scene"
            and registered.platform == DOMAIN
            and registered.unique_id.startswith("saved_")
            and registered.unique_id not in records
        ):
            manager.registry.async_remove(registered.entity_id)

    async_add_entities(UserScene(manager, record) for record in manager.records.values())


class UserScene(BaseScene):
    """A scene whose identity is independent of its mutable title."""

    _attr_has_entity_name = False

    def __init__(self, manager, record):
        self.manager = manager
        self.area_slot = (record.area, record.slot)
        self._attr_unique_id = record.unique_id
        self._last_record = record

    @property
    def suggested_object_id(self):
        record = self._last_record
        return f"user_scenes_{record.area}_{record.slot}_{record.id[:8]}"

    @property
    def record(self):
        record = self.manager.records.get(self.area_slot)
        if record is not None and record.unique_id == self.unique_id:
            self._last_record = record
        return self._last_record

    @property
    def name(self):
        return self.record.name

    @property
    def icon(self):
        return self.record.icon or "mdi:palette"

    async def _async_activate(self, **kwargs):
        # HA assigns the service context immediately before calling this method.
        await self.async_activate_for(self._context, kwargs.get("transition"))

    async def async_activate_for(self, context, transition):
        if context is None:
            raise scene_error("unavailable")
        await self.manager.activate(context, *self.area_slot, self.entity_id, transition)
        if self.manager.platform.entities.get(self.entity_id) is self:
            self.async_set_context(context)
            self._async_record_activation()
            self.async_write_ha_state()
