"""Persist scenes, authorize actions and replay light snapshots."""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass
import logging
from uuid import uuid4

from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
from homeassistant.core import Context, CoreState, HomeAssistant
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers import area_registry as ar, device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store

from .const import AREAS, DEFAULT_SLOTS, DOMAIN, LABELS, MAX_SLOTS, SLOTS, USERS
from .snapshot import capture, replay_payload

_LOGGER = logging.getLogger(__name__)
_IGNORED_PLATFORMS = {"group", "template", "light_group", "switch_as_x", "universal"}


def scene_store(hass, entry_id):
    """Use a private, versioned HA Store for this config entry."""
    return Store(hass, 1, f"{DOMAIN}.{entry_id}", private=True, atomic_writes=True)


def scene_error(key):
    """Build a translated action error."""
    return HomeAssistantError(translation_domain=DOMAIN, translation_key=key)


@dataclass(frozen=True)
class SavedScene:
    """A stored scene, keyed by immutable identity and addressed by area and slot."""

    id: str
    area: str
    slot: int
    name: str
    icon: str | None
    lights: dict[str, dict]

    @property
    def unique_id(self):
        return f"saved_{self.id}"


class SceneManager:
    """Single runtime for the installation's scene collection."""

    def __init__(self, hass: HomeAssistant, entry):
        self.hass = hass
        self.entry = entry
        self.lock = asyncio.Lock()
        self.ready = False
        self.records: dict[tuple[str, int], SavedScene] = {}
        self.areas = ar.async_get(hass)
        self.devices = dr.async_get(hass)
        self.registry = er.async_get(hass)
        self.store = scene_store(hass, entry.entry_id)
        self.platform = None

    @property
    def options(self):
        # Read live so grants and labels change as soon as the options are saved.
        return self.entry.data | self.entry.options

    def area_enabled(self, area):
        return area in self.options.get(AREAS, ()) and self.areas.async_get_area(area) is not None

    async def load(self):
        data = await self.store.async_load()
        if data is None:
            return

        records = {}
        ids = set()
        try:
            for item in data["scenes"]:
                record = SavedScene(**item)
                key = (record.area, record.slot)
                if (
                    not isinstance(record.id, str)
                    or len(record.id) != 32
                    or any(char not in "0123456789abcdef" for char in record.id)
                    or not isinstance(record.area, str)
                    or type(record.slot) is not int
                    or not 1 <= record.slot <= MAX_SLOTS
                    or not isinstance(record.name, str)
                    or not record.name
                    or (record.icon is not None and not isinstance(record.icon, str))
                    or not isinstance(record.lights, dict)
                    or any(not isinstance(value, dict) for value in record.lights.values())
                    or key in records
                    or record.id in ids
                ):
                    raise ValueError("Invalid scene record")
                records[key] = record
                ids.add(record.id)
        except (KeyError, TypeError, ValueError) as err:
            raise scene_error("invalid_store") from err
        self.records = records

    async def save(self, records):
        if self.hass.state is CoreState.stopping:
            raise scene_error("unavailable")
        data = {"scenes": [asdict(record) for record in records.values()]}
        await self.store.async_save(data)
        # Core Store logs some write failures without raising them to callers.
        if await self.store.async_load() != data:
            raise scene_error("write_failed")
        self.records = records

    async def actor(self, context: Context, area: str):
        user = await self.hass.auth.async_get_user(context.user_id) if context.user_id else None
        if (
            user is None
            or not user.is_active
            or user.system_generated
            or not self.area_enabled(area)
            or (not user.is_admin and user.id not in self.options.get(USERS, ()))
        ):
            raise Unauthorized()
        if not self.ready:
            raise scene_error("unavailable")
        return user

    def light(self, registry_id, area):
        entry = self.registry.async_get(registry_id)
        if (
            entry is None
            or entry.id != registry_id
            or entry.domain != "light"
            or entry.disabled
            or entry.platform in _IGNORED_PLATFORMS
        ):
            return None
        device = self.devices.async_get(entry.device_id) if entry.device_id else None
        room = self.areas.async_get_area(area)
        if room is None or (entry.area_id or (device and device.area_id)) != area:
            return None
        labels = set(self.options.get(LABELS, ()))
        if (
            labels.intersection(room.labels)
            or labels.intersection(entry.labels)
            or (device is not None and labels.intersection(device.labels))
        ):
            return None
        state = self.hass.states.get(entry.entity_id)
        if state is not None and "entity_id" in state.attributes:
            return None
        return entry

    @staticmethod
    def can_access(user, entity_id, *, control):
        return user.permissions.check_entity(entity_id, POLICY_READ) and (
            not control or user.permissions.check_entity(entity_id, POLICY_CONTROL)
        )

    def scene_id(self, record):
        return self.registry.async_get_entity_id("scene", DOMAIN, record.unique_id)

    def require_scene(self, user, record, *, control):
        entity_id = self.scene_id(record)
        if entity_id is None:
            if not user.is_admin:
                raise Unauthorized()
            return None
        if not self.can_access(user, entity_id, control=control):
            raise Unauthorized()
        return entity_id

    def targets(self, user, record, *, control):
        eligible = {}
        for registry_id in record.lights:
            if entry := self.light(registry_id, record.area):
                if not self.can_access(user, entry.entity_id, control=control):
                    raise Unauthorized()
                eligible[registry_id] = entry
        return eligible

    def snapshot(self, user, area):
        lights = {}
        for registered in self.registry.entities.values():
            if not (entry := self.light(registered.id, area)):
                continue
            if not self.can_access(user, entry.entity_id, control=True):
                raise Unauthorized()
            state = self.hass.states.get(entry.entity_id)
            if state is not None and (saved := capture(state.state, state.attributes)) is not None:
                lights[entry.id] = saved
        if not lights:
            raise scene_error("no_lights")
        _LOGGER.debug("Captured %d eligible lights", len(lights))
        return lights

    async def activate(self, context, area, slot, entity_id, transition):
        user = await self.actor(context, area)
        record = self.records.get((area, slot))
        if record is None or self.require_scene(user, record, control=True) != entity_id:
            raise scene_error("missing_scene")
        eligible = self.targets(user, record, control=True)
        sent = 0
        # A light may change registry membership while another light is responding.
        # Release the mutation lock during I/O and check scope again for each dispatch.
        for registry_id in eligible:
            user = await self.actor(context, area)
            if (
                self.records.get((area, slot)) is not record
                or self.require_scene(user, record, control=True) != entity_id
                or entity_id not in self.platform.entities
            ):
                raise scene_error("scene_changed")
            if not (entry := self.light(registry_id, area)):
                continue
            if not self.can_access(user, entry.entity_id, control=True):
                raise Unauthorized()
            state = self.hass.states.get(entry.entity_id)
            if state is None or state.state not in {"on", "off"}:
                continue
            if (request := replay_payload(record.lights[registry_id])) is None:
                continue
            service, payload = request
            if transition is not None:
                payload["transition"] = transition
            await self.hass.services.async_call(
                "light", service, {"entity_id": entry.entity_id, **payload},
                blocking=True, context=context,
            )
            sent += 1
        if not sent:
            raise scene_error("no_lights")
        _LOGGER.debug("Replayed scene to %d lights", sent)

    def list_scenes(self, user, area):
        scenes = []
        for (room, slot), record in sorted(self.records.items()):
            if room != area:
                continue
            try:
                entity_id = self.require_scene(user, record, control=False)
                self.targets(user, record, control=False)
            except Unauthorized:
                continue
            scenes.append(
                {"slot": slot, "name": record.name, "icon": record.icon, "entity_id": entity_id}
            )
        return {
            "area_id": area,
            "slot_limit": int(self.options.get(SLOTS, DEFAULT_SLOTS)),
            "scenes": scenes,
        }

    async def mutate(self, service, context, data):
        from .scene import UserScene

        async with self.lock:
            area, slot = data["area_id"], data["slot"]
            user = await self.actor(context, area)
            key = (area, slot)
            old = self.records.get(key)
            if old is not None:
                self.require_scene(user, old, control=True)
                self.targets(user, old, control=True)

            updated = self.records.copy()
            if service == "create":
                if slot > int(self.options.get(SLOTS, DEFAULT_SLOTS)):
                    raise scene_error("slot_limit")
                if old is not None:
                    raise scene_error("slot_occupied")
                updated[key] = SavedScene(
                    uuid4().hex, area, slot, data["name"], data.get("icon"),
                    self.snapshot(user, area),
                )
            elif old is None:
                raise scene_error("missing_scene")
            elif service == "delete":
                del updated[key]
            else:
                lights = self.snapshot(user, area) if service == "update" else old.lights
                updated[key] = SavedScene(
                    old.id, area, slot, data.get("name", old.name),
                    data.get("icon", old.icon), lights,
                )

            await self.save(updated)
            if service == "create":
                await self.platform.async_add_entities([UserScene(self, updated[key])])
                if self.scene_id(updated[key]) is None:
                    raise scene_error("entity_unavailable")
                return

            entity_id = self.scene_id(old)
            if service == "delete":
                if entity := self.platform.entities.get(entity_id):
                    await entity.async_remove(force_remove=True)
                if entity_id is not None:
                    self.registry.async_remove(entity_id)
            elif service == "rename" and entity_id is not None:
                record = updated[key]
                self.registry.async_update_entity(
                    entity_id, original_name=record.name, original_icon=record.icon or "mdi:palette"
                )
                if entity := self.platform.entities.get(entity_id):
                    entity.async_write_ha_state()
