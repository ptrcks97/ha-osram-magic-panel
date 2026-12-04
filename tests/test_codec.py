"""Tests for the pure-Python codec (run with: pytest tests)."""

import importlib.util
import pathlib
import sys

_PATH = (
    pathlib.Path(__file__).parent.parent
    / "custom_components"
    / "osram_magic_panel"
    / "codec.py"
)
_spec = importlib.util.spec_from_file_location("codec", _PATH)
codec = importlib.util.module_from_spec(_spec)
sys.modules["codec"] = codec
_spec.loader.exec_module(codec)


# Real DP dump of a Ledvance Smart+ Planon backlight panel (tuya-local #2683).
PLANON_DPS = {
    "20": True,
    "21": "scene",
    "22": 1000,
    "23": 0,
    "24": "000003e803e8",
    "26": 0,
    "28": "",
    "41": False,
    "51": "AAUAAAPoA+gD6AAA",
}


def test_detect():
    assert codec.detect_scheme(PLANON_DPS) == codec.SCHEME_DP51
    assert codec.detect_scheme({"20": True, "21": "white", "22": 500}) == codec.SCHEME_V2
    assert codec.detect_scheme({"1": True, "2": "white", "3": 255}) == codec.SCHEME_V1


def test_dp51_decode_observed_values():
    assert codec.decode_dp51("AAUAAAPoA+gD6AAA") == [5, 0, 1000, 1000, 1000, 0]
    assert codec.decode_dp51("AAcA2wH0AmwAFAAA") == [7, 219, 500, 620, 20, 0]
    s = codec.Dp51Scheme()
    main = s.decode(codec.CHANNEL_MAIN, PLANON_DPS)
    color = s.decode(codec.CHANNEL_COLOR, PLANON_DPS)
    assert main.is_on and not color.is_on
    assert main.brightness == 255
    assert main.color_temp_kelvin == 2700

    both = dict(PLANON_DPS, **{"51": "AAcA2wH0AmwAFAAA"})
    color = s.decode(codec.CHANNEL_COLOR, both)
    assert color.is_on
    assert color.hs_color == (219.0, 50.0)


def test_dp51_encode_color_keeps_main_and_unknown_bits():
    s = codec.Dp51Scheme()
    out = s.encode(
        codec.CHANNEL_COLOR,
        PLANON_DPS,
        codec.Command(on=True, hs_color=(120, 100), brightness=255),
    )
    assert out["20"] is True
    flags, h, sat, v, wb, wc = codec.decode_dp51(out["51"])
    assert flags == 0x07  # bit2 preserved, main + colour on
    assert (h, sat, v) == (120, 1000, 1000)
    assert (wb, wc) == (1000, 0)


def test_dp51_turn_everything_off_clears_master():
    s = codec.Dp51Scheme()
    out = s.encode(codec.CHANNEL_MAIN, PLANON_DPS, codec.Command(on=False))
    assert out["20"] is False
    assert codec.decode_dp51(out["51"])[0] == 0x04


def test_dp51_white_temp_and_brightness():
    s = codec.Dp51Scheme(2700, 6500)
    out = s.encode(
        codec.CHANNEL_MAIN,
        PLANON_DPS,
        codec.Command(on=True, color_temp_kelvin=6500, brightness=128),
    )
    rec = codec.decode_dp51(out["51"])
    assert rec[5] == 1000
    assert 495 <= rec[4] <= 515


def test_dp51_fallback_without_dp51():
    dps = {k: v for k, v in PLANON_DPS.items() if k != "51"}
    s = codec.Dp51Scheme()
    out = s.encode(codec.CHANNEL_COLOR, dps, codec.Command(on=True, hs_color=(0, 100)))
    assert codec.decode_dp51(out["51"]) is not None


def test_v2_roundtrip():
    dps = {"20": True, "21": "white", "22": 1000, "23": 0, "24": "000003e803e8", "25": ""}
    s = codec.V2Scheme()
    out = s.encode("main", dps, codec.Command(hs_color=(240, 50), brightness=255))
    assert out == {"20": True, "21": "colour", "24": "00f001f403e8"}
    dps.update(out)
    st = s.decode("main", dps)
    assert st.color_mode == "colour" and st.hs_color == (240.0, 50.0) and st.brightness == 255
    out = s.encode("main", dps, codec.Command(effect="Reading"))
    assert out["21"] == "scene" and out["25"] == codec.V2_SCENES["Reading"]
    assert "Reading" in s.capabilities("main", dps).effects


def test_v1_colour():
    s = codec.V1Scheme()
    out = s.encode("main", {"1": True, "2": "white"}, codec.Command(hs_color=(0, 100), brightness=255))
    assert out["5"] == "ff00000000ffff"
    st = s.decode("main", {"1": True, "2": "colour", "5": out["5"]})
    assert st.hs_color[0] == 0 and st.brightness == 255


def test_brightness_scaling_bounds():
    assert codec.ha_to_scale(1, 10, 1000) == 10
    assert codec.ha_to_scale(255, 10, 1000) == 1000
    assert codec.scale_to_ha(10, 10, 1000) == 1
    assert codec.scale_to_ha(1000, 10, 1000) == 255


def test_gradient_hue():
    assert codec.gradient_hue(0) == 0
    assert codec.gradient_hue(0.25) == 90
    assert codec.gradient_hue(1.25) == 90  # wraps around
    # back and forth between two hues, no jump at the end
    assert [codec.gradient_hue(p, 180, 300) for p in (0, 0.25, 0.5, 0.75)] == [180, 240, 300, 240]
    assert codec.gradient_hue(0.5, 300, 420) == 60  # across 0°


def test_v2_mode_switch_keeps_each_modes_settings():
    """Mode selector: white <-> color keeps temperature, color and both brightnesses."""
    # Real values of a v2 panel in color mode with an almost-white RGB color
    dps = {"20": True, "21": "colour", "22": 1000, "23": 500, "24": "0030001403e8", "47": 12}
    s = codec.make_scheme("auto", dps, 2700, 6500)
    assert s.key == "v2"

    state = s.decode("main", dps)
    to_white = s.encode("main", dps, codec.Command(on=True, color_temp_kelvin=state.color_temp_kelvin))
    assert to_white == {"20": True, "21": "white", "23": 500}  # DP 22 (1000) stays untouched
    dps.update(to_white)
    assert s.decode("main", dps).brightness == 255

    state = s.decode("main", dps)
    to_color = s.encode("main", dps, codec.Command(on=True, hs_color=state.hs_color))
    assert to_color == {"20": True, "21": "colour", "24": "0030001403e8"}  # color unchanged
