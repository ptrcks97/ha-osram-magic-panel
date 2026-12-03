"""Tests for the software effects (run with: pytest tests)."""

import importlib.util
import pathlib
import sys

import pytest

_PATH = (
    pathlib.Path(__file__).parent.parent
    / "custom_components"
    / "osram_magic_panel"
    / "effects.py"
)
_spec = importlib.util.spec_from_file_location("effects", _PATH)
effects = importlib.util.module_from_spec(_spec)
sys.modules["effects"] = effects
_spec.loader.exec_module(effects)


def run(key, seconds=120.0, base_hs=None, speed=100.0, seed=1):
    """Simulate an effect like the runner does and return all frames."""
    effect = effects.create(key, base_hs, seed=seed)
    step = effect.interval * (speed / 100.0) / effect.period
    phase, frames = 0.0, []
    for _ in range(int(seconds / effect.interval)):
        phase += step
        frames.append(effect.frame(phase, step))
    return frames


def hue_in(hue, low, high):
    """Hue range check that also works across 0/360 (e.g. 340..40)."""
    hue, low, high = hue % 360, low % 360, high % 360
    return low <= hue <= high if low <= high else hue >= low or hue <= high


@pytest.mark.parametrize("key", list(effects.EFFECTS))
def test_frames_are_valid(key):
    for f in run(key):
        assert 0 <= f.hue < 360
        assert 0 <= f.saturation <= 100
        assert 0 < f.brightness <= 1


@pytest.mark.parametrize("key", list(effects.EFFECTS))
def test_effects_change_over_time(key):
    frames = run(key)
    assert len({(round(f.hue), round(f.brightness, 2)) for f in frames}) > 3


@pytest.mark.parametrize(
    "key, low, high",
    [
        ("fire", 0, 40),  # red to orange-yellow
        ("candle", 20, 40),  # warm orange
        ("water", 165, 245),  # turquoise to blue
        ("aurora", 90, 290),  # green to purple
        ("sunset", 340, 40),  # pink, red, orange (across 0)
    ],
)
def test_effect_colors_stay_in_theme(key, low, high):
    assert all(hue_in(f.hue, low, high) for f in run(key))


def test_rainbow_covers_the_wheel():
    hues = [f.hue for f in run("rainbow", seconds=60)]
    assert min(hues) < 20 and max(hues) > 340


def test_breathe_keeps_the_base_color():
    frames = run("breathe", base_hs=(280.0, 70.0))
    assert {(f.hue, f.saturation) for f in frames} == {(280.0, 70.0)}
    assert min(f.brightness for f in frames) < 0.2 < 0.95 < max(f.brightness for f in frames)


def test_party_jumps_to_clearly_different_colors():
    hues = [f.hue for f in run("party", seconds=20)]
    changes = [(a, b) for a, b in zip(hues, hues[1:]) if a != b]
    assert len(changes) >= 10
    for a, b in changes:
        diff = abs(a - b) % 360
        assert min(diff, 360 - diff) >= 89.9


def test_speed_makes_effects_faster():
    slow = [f.hue for f in run("rainbow", seconds=10, speed=50)]
    fast = [f.hue for f in run("rainbow", seconds=10, speed=200)]
    assert max(fast) > max(slow) * 3


def test_names_map_back_to_keys():
    assert effects.NAMES["Fire"] == "fire"
    assert set(effects.NAMES.values()) == set(effects.EFFECTS)


def test_unknown_effect_raises():
    with pytest.raises(KeyError):
        effects.create("lava")
