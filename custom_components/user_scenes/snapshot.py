"""Build a narrow, JSON-safe snapshot and exact light-service payload."""

from collections.abc import Mapping
from math import isfinite

_COLOR_ATTRIBUTES = {
    "color_temp": "color_temp_kelvin",
    "hs": "hs_color",
    "xy": "xy_color",
    "rgb": "rgb_color",
    "rgbw": "rgbw_color",
    "rgbww": "rgbww_color",
}
_CHANNEL_LIMITS = {
    "hs_color": (360, 100),
    "xy_color": (1, 1),
    "rgb_color": (255,) * 3,
    "rgbw_color": (255,) * 4,
    "rgbww_color": (255,) * 5,
}


def _in_range(value, minimum, maximum):
    return (
        type(value) in (int, float)
        and minimum <= value <= maximum
        and isfinite(value)
    )


def capture(state: str, attributes: Mapping) -> dict | None:
    """Capture on/off, brightness, and at most one native color representation."""
    if state == "off":
        return {"state": "off"}
    if state != "on":
        return None

    snapshot = {"state": "on"}
    mode = attributes.get("color_mode")
    if not isinstance(mode, str):
        mode = ""
    if mode in {"brightness", "white"} or mode in _COLOR_ATTRIBUTES:
        brightness = attributes.get("brightness")
        if type(brightness) is int and 1 <= brightness <= 255:
            snapshot["color_mode"] = mode
            snapshot["brightness"] = brightness

    if (key := _COLOR_ATTRIBUTES.get(mode)) is not None:
        value = attributes.get(key)
        if key == "color_temp_kelvin":
            if type(value) is int and 1 <= value <= 100_000:
                snapshot["color_mode"] = mode
                snapshot[key] = value
        elif isinstance(value, (tuple, list)):
            limits = _CHANNEL_LIMITS[key]
            if len(value) == len(limits) and all(
                _in_range(channel, 0, upper)
                and (key in {"xy_color", "hs_color"} or type(channel) is int)
                for channel, upper in zip(value, limits)
            ):
                snapshot["color_mode"] = mode
                snapshot[key] = list(value)
    return snapshot


def replay_payload(snapshot: Mapping) -> tuple[str, dict] | None:
    """Revalidate stored attributes before producing a light action."""
    clean = capture(snapshot.get("state"), snapshot)
    if clean is None:
        return None
    if clean.pop("state") == "off":
        return "turn_off", {}
    if clean.pop("color_mode", None) == "white":
        clean["white"] = clean.pop("brightness")
    return "turn_on", clean
