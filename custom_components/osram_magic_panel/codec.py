"""Encoding/decoding of the Tuya datapoints (DPs) used by Osram/Ledvance lights.

This module is pure Python on purpose (no Home Assistant imports), so it can be
unit-tested without a Home Assistant installation.

Three DP layouts are supported:

* ``dp51``  – Ledvance "Planon / Magic / Backlight" panels. DP 51 holds a
  base64 encoded 12 byte record (big endian, six unsigned 16-bit values)::

      flags, hue (0-360), saturation (0-1000), value (0-1000),
      white brightness (0-1000), white temperature (0-1000)

  ``flags`` bit 0 = main (white) light on, bit 1 = colour light on.
  DP 20 is the master switch, DP 22/23/24 are the "standard" DPs which the
  firmware also reports, used as fallback when DP 51 has not been reported yet.

* ``v2``    – Standard Tuya lights: DP 20 switch, 21 mode, 22 brightness
  (10-1000), 23 colour temperature (0-1000), 24 colour (hex HHHHSSSSVVVV),
  25 scene.

* ``v1``    – Old Tuya lights: DP 1 switch, 2 mode, 3 brightness (25-255),
  4 colour temperature (0-255), 5 colour (hex RRGGBB0HHHSSVV).
"""

from __future__ import annotations

import base64
import binascii
import colorsys
import struct
from dataclasses import dataclass, field
from typing import Any

SCHEME_AUTO = "auto"
SCHEME_DP51 = "dp51"
SCHEME_V2 = "v2"
SCHEME_V1 = "v1"
SCHEMES = [SCHEME_AUTO, SCHEME_DP51, SCHEME_V2, SCHEME_V1]

CHANNEL_MAIN = "main"
CHANNEL_COLOR = "color"

MODE_WHITE = "white"
MODE_COLOR = "colour"
MODE_SCENE = "scene"

# Default Tuya "v2" scenes (DP 25), as used by the Tuya / SmartLife apps.
V2_SCENES: dict[str, str] = {
    "Night": "000e0d0000000000000000c80000",
    "Reading": "010e0d0000000000000003e801f4",
    "Working": "020e0d0000000000000003e803e8",
    "Leisure": "030e0d0000000000000001f401f4",
    "Soft": "04464602007803e803e800000000464602007803e8000a00000000",
    "Colorful": (
        "05464601000003e803e800000000464601007803e803e800000000"
        "46460100f003e803e800000000464601003d03e803e800000000"
        "46460100ae03e803e800000000464601011303e803e800000000"
    ),
    "Dazzling": (
        "06464601000003e803e800000000464601007803e803e800000000"
        "46460100f003e803e800000000"
    ),
    "Gorgeous": (
        "07464602000003e803e800000000464602007803e803e800000000"
        "46460200f003e803e800000000464602003d03e803e800000000"
        "46460200ae03e803e800000000464602011303e803e800000000"
    ),
}


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def ha_to_scale(brightness: int, low: int, high: int) -> int:
    """HA brightness 1..255 -> device range low..high."""
    brightness = _clamp(brightness, 1, 255)
    return int(round(low + (brightness - 1) * (high - low) / 254))


def scale_to_ha(value: int, low: int, high: int) -> int:
    """Device range low..high -> HA brightness 1..255."""
    value = _clamp(value, low, high)
    return int(round(1 + (value - low) * 254 / (high - low)))


def kelvin_to_scale(kelvin: int, kmin: int, kmax: int, high: int) -> int:
    kelvin = _clamp(kelvin, kmin, kmax)
    return int(round((kelvin - kmin) * high / (kmax - kmin)))


def scale_to_kelvin(value: int, kmin: int, kmax: int, high: int) -> int:
    value = _clamp(value, 0, high)
    return int(round(kmin + value * (kmax - kmin) / high))


def gradient_hue(
    phase: float, hue_from: float | None = None, hue_to: float | None = None
) -> float:
    """Hue (0-360) of a color gradient at position ``phase`` (1.0 = one cycle).

    Without hue_from/hue_to: one full turn of the color wheel.
    With both: back and forth between the two values (triangle wave, no jumps);
    hue_to may exceed 360, e.g. 300 -> 420 = purple -> red -> yellow.
    """
    phase %= 1.0
    if hue_from is None or hue_to is None:
        return phase * 360.0
    share = 1 - abs(1 - 2 * phase)  # 0 → 1 → 0
    return (hue_from + (hue_to - hue_from) * share) % 360.0


def _as_bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.lower() in ("true", "1", "on")
    return bool(value)


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


@dataclass
class ChannelState:
    """State of one light channel, already in Home Assistant units."""

    is_on: bool = False
    brightness: int | None = None  # 1..255
    color_temp_kelvin: int | None = None
    hs_color: tuple[float, float] | None = None  # hue 0..360, sat 0..100
    color_mode: str = MODE_WHITE  # white | colour | scene
    effect: str | None = None


@dataclass
class Command:
    """A turn_on/turn_off request in Home Assistant units."""

    on: bool = True
    brightness: int | None = None
    color_temp_kelvin: int | None = None
    hs_color: tuple[float, float] | None = None
    effect: str | None = None


@dataclass
class Capabilities:
    """What a channel supports."""

    color_temp: bool = False
    color: bool = False
    brightness: bool = True
    effects: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- #
# Scheme detection
# --------------------------------------------------------------------------- #
def decode_dp51(raw: Any) -> list[int] | None:
    """Decode the base64 DP 51 record into six ints, or None if invalid."""
    if not isinstance(raw, str) or not raw:
        return None
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        return None
    if len(data) < 12:
        return None
    return list(struct.unpack(">6H", data[:12]))


def encode_dp51(values: list[int]) -> str:
    vals = [int(_clamp(v, 0, 0xFFFF)) for v in values]
    return base64.b64encode(struct.pack(">6H", *vals)).decode("ascii")


def detect_scheme(dps: dict[str, Any]) -> str:
    """Guess the DP layout from a status dump."""
    if decode_dp51(dps.get("51")) is not None:
        return SCHEME_DP51
    if "20" in dps:
        return SCHEME_V2
    if "1" in dps and ("2" in dps or "3" in dps or "5" in dps):
        return SCHEME_V1
    # Panels sometimes report only DP 20..24 after a reconnect.
    return SCHEME_V2


# --------------------------------------------------------------------------- #
# Schemes
# --------------------------------------------------------------------------- #
class BaseScheme:
    key = ""

    def __init__(self, kelvin_min: int = 2700, kelvin_max: int = 6500) -> None:
        self.kelvin_min = kelvin_min
        self.kelvin_max = kelvin_max

    def channels(self, dps: dict[str, Any]) -> list[str]:
        raise NotImplementedError

    def capabilities(self, channel: str, dps: dict[str, Any]) -> Capabilities:
        raise NotImplementedError

    def decode(self, channel: str, dps: dict[str, Any]) -> ChannelState:
        raise NotImplementedError

    def encode(self, channel: str, dps: dict[str, Any], cmd: Command) -> dict[str, Any]:
        raise NotImplementedError


class Dp51Scheme(BaseScheme):
    """Ledvance panels with white main light and RGB (backlight/magic) light."""

    key = SCHEME_DP51

    def channels(self, dps):
        return [CHANNEL_MAIN, CHANNEL_COLOR]

    def capabilities(self, channel, dps):
        if channel == CHANNEL_MAIN:
            return Capabilities(color_temp=True)
        return Capabilities(color=True)

    def _record(self, dps: dict[str, Any]) -> list[int]:
        rec = decode_dp51(dps.get("51"))
        if rec is not None:
            return rec
        # Fallback: rebuild from the standard DPs.
        master = _as_bool(dps.get("20", False))
        mode = dps.get("21", MODE_WHITE)
        h, s, v = _parse_v2_colour(dps.get("24"))
        flags = 0
        if master:
            flags = 0x02 if mode == MODE_COLOR else 0x01
        return [
            flags,
            h,
            s,
            v,
            _as_int(dps.get("22"), 1000),
            _as_int(dps.get("23"), 0),
        ]

    def decode(self, channel, dps):
        flags, h, s, v, wb, wc = self._record(dps)
        master = _as_bool(dps.get("20", True))
        if channel == CHANNEL_MAIN:
            return ChannelState(
                is_on=master and bool(flags & 0x01),
                brightness=scale_to_ha(max(wb, 10), 10, 1000),
                color_temp_kelvin=scale_to_kelvin(
                    wc, self.kelvin_min, self.kelvin_max, 1000
                ),
                color_mode=MODE_WHITE,
            )
        return ChannelState(
            is_on=master and bool(flags & 0x02),
            brightness=scale_to_ha(max(v, 10), 10, 1000),
            hs_color=(float(h % 361), round(s / 10, 1)),
            color_mode=MODE_COLOR,
        )

    def encode(self, channel, dps, cmd):
        flags, h, s, v, wb, wc = self._record(dps)
        bit = 0x01 if channel == CHANNEL_MAIN else 0x02
        if not cmd.on:
            flags &= ~bit
        else:
            flags |= bit
            if channel == CHANNEL_MAIN:
                if cmd.brightness is not None:
                    wb = ha_to_scale(cmd.brightness, 10, 1000)
                if cmd.color_temp_kelvin is not None:
                    wc = kelvin_to_scale(
                        cmd.color_temp_kelvin, self.kelvin_min, self.kelvin_max, 1000
                    )
                wb = max(wb, 10)
            else:
                if cmd.brightness is not None:
                    v = ha_to_scale(cmd.brightness, 10, 1000)
                if cmd.hs_color is not None:
                    h = int(round(cmd.hs_color[0])) % 360
                    s = int(round(_clamp(cmd.hs_color[1], 0, 100) * 10))
                v = max(v, 10)
        any_on = bool(flags & 0x03)
        return {"51": encode_dp51([flags, h, s, v, wb, wc]), "20": any_on}


def _parse_v2_colour(raw: Any) -> tuple[int, int, int]:
    if isinstance(raw, str) and len(raw) >= 12:
        try:
            return int(raw[0:4], 16), int(raw[4:8], 16), int(raw[8:12], 16)
        except ValueError:
            pass
    return 0, 1000, 1000


def _format_v2_colour(h: int, s: int, v: int) -> str:
    return f"{int(h) % 360:04x}{int(s):04x}{int(v):04x}"


class V2Scheme(BaseScheme):
    key = SCHEME_V2

    def channels(self, dps):
        return [CHANNEL_MAIN]

    def capabilities(self, channel, dps):
        has_ct = "23" in dps
        has_color = "24" in dps
        # If the device has not reported anything useful assume a full RGBTW.
        if not has_ct and not has_color:
            has_ct = has_color = True
        effects = list(V2_SCENES) if "25" in dps else []
        return Capabilities(color_temp=has_ct, color=has_color, effects=effects)

    def decode(self, channel, dps):
        mode = dps.get("21", MODE_WHITE)
        h, s, v = _parse_v2_colour(dps.get("24"))
        state = ChannelState(is_on=_as_bool(dps.get("20", False)))
        state.color_temp_kelvin = scale_to_kelvin(
            _as_int(dps.get("23"), 0), self.kelvin_min, self.kelvin_max, 1000
        )
        state.hs_color = (float(h % 361), round(s / 10, 1))
        if mode == MODE_COLOR:
            state.color_mode = MODE_COLOR
            state.brightness = scale_to_ha(max(v, 10), 10, 1000)
        elif mode == MODE_SCENE:
            state.color_mode = MODE_SCENE
            raw = dps.get("25")
            state.effect = next((n for n, val in V2_SCENES.items() if val == raw), None)
            state.brightness = scale_to_ha(_as_int(dps.get("22"), 1000), 10, 1000)
        else:
            state.color_mode = MODE_WHITE
            state.brightness = scale_to_ha(_as_int(dps.get("22"), 1000), 10, 1000)
        return state

    def encode(self, channel, dps, cmd):
        if not cmd.on:
            return {"20": False}
        out: dict[str, Any] = {"20": True}
        mode = dps.get("21", MODE_WHITE)
        h, s, v = _parse_v2_colour(dps.get("24"))
        if cmd.effect is not None and cmd.effect in V2_SCENES:
            out["21"] = MODE_SCENE
            out["25"] = V2_SCENES[cmd.effect]
            return out
        if cmd.hs_color is not None:
            h = int(round(cmd.hs_color[0])) % 360
            s = int(round(_clamp(cmd.hs_color[1], 0, 100) * 10))
            if cmd.brightness is not None:
                v = ha_to_scale(cmd.brightness, 10, 1000)
            out["21"] = MODE_COLOR
            out["24"] = _format_v2_colour(h, s, max(v, 10))
        elif cmd.color_temp_kelvin is not None:
            out["21"] = MODE_WHITE
            out["23"] = kelvin_to_scale(
                cmd.color_temp_kelvin, self.kelvin_min, self.kelvin_max, 1000
            )
            if cmd.brightness is not None:
                out["22"] = ha_to_scale(cmd.brightness, 10, 1000)
        elif cmd.brightness is not None:
            if mode == MODE_COLOR:
                out["24"] = _format_v2_colour(
                    h, s, ha_to_scale(cmd.brightness, 10, 1000)
                )
            else:
                if mode == MODE_SCENE:
                    out["21"] = MODE_WHITE
                out["22"] = ha_to_scale(cmd.brightness, 10, 1000)
        return out


def _parse_v1_colour(raw: Any) -> tuple[int, int, int]:
    """'rrggbb0hhhssvv' -> hue 0-360, sat 0-255, val 0-255."""
    if isinstance(raw, str) and len(raw) >= 14:
        try:
            return int(raw[6:10], 16), int(raw[10:12], 16), int(raw[12:14], 16)
        except ValueError:
            pass
    return 0, 255, 255


def _format_v1_colour(h: int, s: int, v: int) -> str:
    r, g, b = colorsys.hsv_to_rgb((h % 360) / 360, s / 255, v / 255)
    return (
        f"{round(r * 255):02x}{round(g * 255):02x}{round(b * 255):02x}"
        f"{int(h) % 360:04x}{int(s):02x}{int(v):02x}"
    )


class V1Scheme(BaseScheme):
    key = SCHEME_V1

    def channels(self, dps):
        return [CHANNEL_MAIN]

    def capabilities(self, channel, dps):
        return Capabilities(color_temp=True, color=True)

    def decode(self, channel, dps):
        mode = dps.get("2", MODE_WHITE)
        h, s, v = _parse_v1_colour(dps.get("5"))
        state = ChannelState(is_on=_as_bool(dps.get("1", False)))
        state.color_temp_kelvin = scale_to_kelvin(
            _as_int(dps.get("4"), 0), self.kelvin_min, self.kelvin_max, 255
        )
        state.hs_color = (float(h % 361), round(s * 100 / 255, 1))
        if mode == MODE_COLOR:
            state.color_mode = MODE_COLOR
            state.brightness = scale_to_ha(max(v, 25), 25, 255)
        else:
            state.color_mode = MODE_WHITE
            state.brightness = scale_to_ha(_as_int(dps.get("3"), 255), 25, 255)
        return state

    def encode(self, channel, dps, cmd):
        if not cmd.on:
            return {"1": False}
        out: dict[str, Any] = {"1": True}
        mode = dps.get("2", MODE_WHITE)
        h, s, v = _parse_v1_colour(dps.get("5"))
        if cmd.hs_color is not None:
            h = int(round(cmd.hs_color[0])) % 360
            s = int(round(_clamp(cmd.hs_color[1], 0, 100) * 255 / 100))
            if cmd.brightness is not None:
                v = ha_to_scale(cmd.brightness, 25, 255)
            out["2"] = MODE_COLOR
            out["5"] = _format_v1_colour(h, s, max(v, 25))
        elif cmd.color_temp_kelvin is not None:
            out["2"] = MODE_WHITE
            out["4"] = kelvin_to_scale(
                cmd.color_temp_kelvin, self.kelvin_min, self.kelvin_max, 255
            )
            if cmd.brightness is not None:
                out["3"] = ha_to_scale(cmd.brightness, 25, 255)
        elif cmd.brightness is not None:
            if mode == MODE_COLOR:
                out["5"] = _format_v1_colour(h, s, ha_to_scale(cmd.brightness, 25, 255))
            else:
                out["3"] = ha_to_scale(cmd.brightness, 25, 255)
        return out


def make_scheme(key: str, dps: dict[str, Any], kelvin_min: int, kelvin_max: int) -> BaseScheme:
    if key == SCHEME_AUTO:
        key = detect_scheme(dps)
    cls = {SCHEME_DP51: Dp51Scheme, SCHEME_V2: V2Scheme, SCHEME_V1: V1Scheme}[key]
    return cls(kelvin_min, kelvin_max)
