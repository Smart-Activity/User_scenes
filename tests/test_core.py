"""Exercise real HA registries, config flow, storage and public action routing."""

import asyncio
from pathlib import Path
import shutil
import tempfile
import unittest

try:
    from homeassistant.auth.const import GROUP_ID_READ_ONLY, GROUP_ID_USER
except ModuleNotFoundError as err:
    if err.name != "homeassistant":
        raise
    raise unittest.SkipTest("Run with the official Home Assistant Core 2026.12.0 image") from err

import probatio

from homeassistant.bootstrap import async_from_config_dict
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import __version__
from homeassistant.core import Context, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr


class CoreTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertEqual(__version__, "2026.12.0")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        source = Path(__file__).resolve().parents[1] / "custom_components"
        shutil.copytree(source, Path(temp.name) / "custom_components",
                        ignore=shutil.ignore_patterns("__pycache__"))
        self.hass = HomeAssistant(temp.name)
        self.hass.config.skip_pip = True
        self.addAsyncCleanup(self.hass.async_stop, force=True)
        self.assertIsNotNone(await async_from_config_dict({"light": [{"platform": "demo"}]}, self.hass))
        await self.hass.async_start()
        await self.hass.async_block_till_done()

        await self.hass.auth.async_create_user("Owner")
        member = await self.hass.auth.async_create_user("Member", group_ids=[GROUP_ID_USER])
        guest = await self.hass.auth.async_create_user("Guest", group_ids=[GROUP_ID_USER])
        readonly = await self.hass.auth.async_create_user("Reader", group_ids=[GROUP_ID_READ_ONLY])
        self.assertFalse(member.is_admin)
        self.member = Context(user_id=member.id)
        self.guest = Context(user_id=guest.id)
        self.reader = Context(user_id=readonly.id)

        areas = ar.async_get(self.hass)
        self.area = areas.async_create("Library").id
        self.other = areas.async_create("Office").id
        registry = er.async_get(self.hass)
        lights = sorted(
            item.entity_id for item in registry.entities.values()
            if item.domain == "light" and item.platform == "demo"
        )
        self.assertGreaterEqual(len(lights), 3)
        self.light, self.excluded, self.moved = lights[:3]
        self.label = lr.async_get(self.hass).async_create("Skip saved scenes").label_id
        for light in lights[:3]:
            registry.async_update_entity(light, area_id=self.area)
        registry.async_update_entity(self.excluded, labels={self.label})

        flow = self.hass.config_entries.flow
        form = await flow.async_init("user_scenes", context={"source": SOURCE_USER})
        self.assertEqual(form["type"], FlowResultType.FORM)
        result = await flow.async_configure(form["flow_id"], {
            "areas": [self.area], "slots": 2, "excluded_labels": [self.label],
            "users": [member.id, readonly.id],
        })
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY, result)
        self.entry = result["result"]
        self.assertTrue(self.hass.services.has_service("user_scenes", "create"))

    async def action(self, service, *, context=None, **data):
        return await self.hass.services.async_call(
            "user_scenes", service, {"area_id": self.area, **data},
            context=self.member if context is None else context,
            blocking=True, return_response=service == "list",
        )

    async def light_to(self, entity_id, state):
        await self.hass.services.async_call(
            "light", f"turn_{state}", {"entity_id": entity_id},
            context=self.member, blocking=True,
        )
        self.assertTrue(self.hass.states.is_state(entity_id, state))

    async def test_crud_persistence_native_activation_and_scope(self):
        for light in (self.light, self.excluded, self.moved):
            await self.light_to(light, "off")
        await self.action("create", slot=1, name="Reading", icon="mdi:book")
        listed = await self.action("list")
        entity_id = listed["scenes"][0]["entity_id"]
        self.assertTrue(entity_id.startswith("scene.user_scenes_"))

        await self.action("rename", slot=1, name="Study")
        self.assertEqual(self.hass.states.get(entity_id).name, "Study")
        self.assertTrue(await self.hass.config_entries.async_reload(self.entry.entry_id))
        self.assertEqual((await self.action("list"))["scenes"], [
            {"slot": 1, "entity_id": entity_id, "name": "Study", "icon": "mdi:book"}
        ])

        er.async_get(self.hass).async_update_entity(self.moved, area_id=self.other)
        for light in (self.light, self.excluded, self.moved):
            await self.light_to(light, "on")
        scene = self.hass.states.get(entity_id)
        for context in (self.guest, Context()):
            with self.assertRaises(Unauthorized):
                await self.hass.services.async_call(
                    "scene", "turn_on", {"entity_id": entity_id},
                    context=context, blocking=True,
                )
        self.assertEqual(self.hass.states.get(entity_id).state, scene.state)
        self.assertTrue(self.hass.states.is_state(self.light, "on"))
        await self.hass.services.async_call(
            "scene", "turn_on", {"entity_id": entity_id},
            context=self.member, blocking=True,
        )
        self.assertTrue(self.hass.states.is_state(self.light, "off"))
        for light in (self.excluded, self.moved):
            self.assertTrue(self.hass.states.is_state(light, "on"))
        self.assertEqual(self.hass.states.get(entity_id).context.user_id, self.member.user_id)

        await self.light_to(self.light, "on")
        await self.action("update", slot=1)
        await self.light_to(self.light, "off")
        await self.action("activate", slot=1)
        self.assertTrue(self.hass.states.is_state(self.light, "on"))
        await self.action("delete", slot=1)
        self.assertIsNone(self.hass.states.get(entity_id))
        self.assertTrue(await self.hass.config_entries.async_reload(self.entry.entry_id))
        self.assertEqual((await self.action("list"))["scenes"], [])

    async def test_action_authorization_validation_and_single_writer(self):
        with self.assertRaises(Unauthorized):
            await self.action("list", context=self.guest)
        with self.assertRaises(Unauthorized):
            await self.action("create", slot=1, name="Denied", context=self.reader)
        with self.assertRaises(Unauthorized):
            await self.action("create", area_id=self.other, slot=1, name="Other")
        with self.assertRaises((HomeAssistantError, probatio.Invalid)):
            await self.action("create", slot=1, name="Extra", entity_id="switch.proxy")
        with self.assertRaises(HomeAssistantError):
            await self.action("create", slot=3, name="Above limit")
        results = await asyncio.gather(
            self.action("create", slot=1, name="A"), self.action("create", slot=1, name="B"),
            return_exceptions=True,
        )
        self.assertEqual(sum(result is None for result in results), 1)
        self.assertEqual(sum(isinstance(result, HomeAssistantError) for result in results), 1)
        self.assertEqual(len((await self.action("list", context=self.reader))["scenes"]), 1)
        for action, data in (
            ("update", {}), ("rename", {"name": "Denied"}), ("activate", {}), ("delete", {}),
        ):
            with self.assertRaises(Unauthorized):
                await self.action(action, context=self.guest, slot=1, **data)

    async def test_options_revoke_access_and_preserve_existing_slots(self):
        await self.action("create", slot=2, name="Preserved")
        options = self.hass.config_entries.options
        form = await options.async_init(self.entry.entry_id)
        self.assertEqual(form["type"], FlowResultType.FORM)
        result = await options.async_configure(form["flow_id"], {
            "areas": [self.area], "slots": 1, "excluded_labels": [], "users": [],
        })
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        await self.hass.async_block_till_done()
        with self.assertRaises(Unauthorized):
            await self.action("list")
        owner = await self.hass.auth.async_get_owner()
        listed = await self.action("list", context=Context(user_id=owner.id))
        self.assertEqual(listed["slot_limit"], 1)
        self.assertEqual(listed["scenes"][0]["slot"], 2)


    async def test_post_capture_label_and_entity_id_change(self):
        await self.light_to(self.light, "off")
        await self.light_to(self.moved, "off")
        await self.action("create", slot=1, name="Captured")
        registry = er.async_get(self.hass)
        registry.async_update_entity(self.moved, labels={self.label})
        renamed = "light.user_scenes_test_renamed"
        registry.async_update_entity(self.light, new_entity_id=renamed)
        await self.hass.async_block_till_done()
        await self.light_to(renamed, "on")
        await self.light_to(self.moved, "on")
        await self.action("activate", slot=1)
        self.assertTrue(self.hass.states.is_state(renamed, "off"))
        self.assertTrue(self.hass.states.is_state(self.moved, "on"))
