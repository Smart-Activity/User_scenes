"""Register validated Home Assistant actions."""

import asyncio
import re

import probatio

from homeassistant.core import SupportsResponse

from .const import DOMAIN, MAX_SLOTS
from .manager import scene_error


def _text(value):
    if not isinstance(value, str) or not (value := value.strip()) or len(value) > 100:
        raise probatio.Invalid("Expected 1–100 characters")
    return value


def _icon(value):
    value = _text(value)
    if not re.fullmatch(r"[a-z0-9_-]+:[a-z0-9_-]+", value):
        raise probatio.Invalid("Expected an icon such as mdi:palette")
    return value


def _slot(value):
    if type(value) not in (int, float) or not 1 <= value <= MAX_SLOTS or value != int(value):
        raise probatio.Invalid("Expected a whole slot number between 1 and 100")
    return int(value)


def _transition(value):
    if type(value) not in (int, float) or not 0 <= value <= 6553:
        raise probatio.Invalid("Expected a transition between 0 and 6553 seconds")
    return float(value)


_AREA = {probatio.Required("area_id"): _text}
_SLOT = {**_AREA, probatio.Required("slot"): _slot}
_NAME = {probatio.Required("name"): _text, probatio.Optional("icon"): _icon}
SCHEMAS = {
    "create": {**_SLOT, **_NAME},
    "update": _SLOT,
    "activate": {**_SLOT, probatio.Optional("transition"): _transition},
    "rename": {**_SLOT, **_NAME},
    "delete": _SLOT,
    "list": _AREA,
}


def register_actions(hass, manager):
    """Use only the authenticated service context to identify the actor."""

    async def handle(call):
        if call.service in {"create", "update", "rename", "delete"}:
            # Complete a transaction even if its API caller disconnects during the write.
            task = hass.async_create_task(
                manager.mutate(call.service, call.context, call.data), f"{DOMAIN} {call.service}"
            )
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                await task
                raise
            return None

        area = call.data["area_id"]
        user = await manager.actor(call.context, area)
        if call.service == "list":
            return manager.list_scenes(user, area)

        record = manager.records.get((area, call.data["slot"]))
        if record is None:
            raise scene_error("missing_scene")
        entity_id = manager.require_scene(user, record, control=True)
        if not (scene := manager.platform.entities.get(entity_id)):
            raise scene_error("entity_unavailable")
        await scene.async_activate_for(call.context, call.data.get("transition"))
        return None

    for service, schema in SCHEMAS.items():
        hass.services.async_register(
            DOMAIN, service, handle, schema=probatio.Schema(schema),
            supports_response=SupportsResponse.ONLY if service == "list" else SupportsResponse.NONE,
        )
