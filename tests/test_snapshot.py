"""Test the snapshot allowlist without a Home Assistant runtime."""

import math
from pathlib import Path
import runpy
import unittest

_snapshot = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "custom_components/user_scenes/snapshot.py")
)
capture = _snapshot["capture"]
replay_payload = _snapshot["replay_payload"]


class SnapshotTest(unittest.TestCase):
    def test_native_color_modes(self):
        for mode, attr, value in (
            ("hs", "hs_color", [180, 50]),
            ("xy", "xy_color", [0.35, 0.3]),
            ("rgb", "rgb_color", [255, 0, 10]),
            ("rgbw", "rgbw_color", [10, 20, 30, 40]),
            ("rgbww", "rgbww_color", [0, 1, 2, 3, 4]),
            ("color_temp", "color_temp_kelvin", 2700),
        ):
            with self.subTest(mode=mode):
                saved = capture("on", {"color_mode": mode, attr: value, "brightness": 128})
                self.assertEqual(replay_payload(saved), ("turn_on", {attr: value, "brightness": 128}))

    def test_ignore_derived_colors_and_arbitrary_attributes(self):
        saved = capture("on", {
            "color_mode": "hs", "hs_color": (250, 50), "rgb_color": (12, 12, 12),
            "effect": "test", "flash": "long", "entity_id": "light.other",
            "device_id": "any", "transition": 55,
        })
        self.assertEqual(saved, {"state": "on", "color_mode": "hs", "hs_color": [250, 50]})
        self.assertEqual(replay_payload(saved), ("turn_on", {"hs_color": [250, 50]}))

    def test_off_unknown_and_white(self):
        self.assertEqual(replay_payload(capture("off", {"brightness": 10})), ("turn_off", {}))
        self.assertIsNone(capture("unavailable", {}))
        self.assertIsNone(capture("unknown", {}))
        self.assertEqual(replay_payload({"state": "on", "color_mode": "white", "brightness": 33}),
                         ("turn_on", {"white": 33}))

    def test_invalid_values_and_tampered_snapshot(self):
        for value in (True, -1, 256, "8", math.inf, math.nan, 10**500):
            with self.subTest(value=value):
                self.assertEqual(capture("on", {"color_mode": "brightness", "brightness": value}),
                                 {"state": "on"})
        self.assertEqual(replay_payload({
            "state": "on", "color_mode": "rgb", "rgb_color": [0, 256, 1],
            "area_id": "all", "entity_id": "light.victim", "transition": 999999,
        }), ("turn_on", {}))
        self.assertIsNone(replay_payload({"state": "toggle"}))
