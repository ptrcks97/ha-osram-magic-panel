"""Software light effects (rainbow, water, fire ...).

Pure Python without Home Assistant imports, shared by the integration and
``panel_cli.py``. An effect only computes colors; sending them to the light is
done by the caller in a loop:

    effect = create("fire")
    phase = 0.0
    while running:
        step = elapsed_seconds * speed / effect.period
        phase += step
        frame = effect.frame(phase, step)   # -> hue, saturation, brightness
        ...send frame...
        sleep(effect.interval)

``phase`` counts cycles (1.0 = one cycle of the effect at 100 % speed, it keeps
growing), ``step`` is the phase advanced since the previous frame.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

TAU = 2 * math.pi


@dataclass(frozen=True)
class Frame:
    """One color of an effect."""

    hue: float  # 0-360
    saturation: float  # 0-100
    brightness: float  # 0-1, relative to the light's base brightness


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _frame(hue: float, saturation: float, brightness: float) -> Frame:
    return Frame(hue % 360.0, _clamp(saturation, 0, 100), _clamp(brightness, 0.02, 1.0))


def _triangle(phase: float) -> float:
    """0 -> 1 -> 0 over one cycle, without jumps."""
    return 1 - abs(1 - 2 * (phase % 1.0))


class Effect:
    """Base class. Subclasses set the class attributes and implement frame()."""

    key = ""
    name = ""
    period = 60.0  # seconds per cycle at 100 % speed
    interval = 1.0  # seconds between two commands

    def __init__(
        self, base_hs: tuple[float, float] | None = None, seed: int | None = None
    ) -> None:
        self.base_hue, self.base_saturation = base_hs or (30.0, 100.0)
        self.rng = random.Random(seed)

    def frame(self, phase: float, step: float) -> Frame:
        raise NotImplementedError


class Rainbow(Effect):
    """Endless trip around the color wheel."""

    key, name, period, interval = "rainbow", "Rainbow", 60.0, 1.0

    def frame(self, phase, step):
        return _frame(phase * 360.0, 100, 1.0)


class Water(Effect):
    """Blues and turquoise with slowly rolling waves of brightness."""

    key, name, period, interval = "water", "Water", 30.0, 1.0

    def frame(self, phase, step):
        hue = 205 + 22 * math.sin(TAU * phase) + 8 * math.sin(TAU * 2.7 * phase + 1)
        sat = 85 + 15 * math.sin(TAU * 1.3 * phase + 2)
        bri = 0.75 + 0.2 * math.sin(TAU * 1.7 * phase) + 0.05 * math.sin(TAU * 4.1 * phase)
        return _frame(hue, sat, bri)


class _Flicker(Effect):
    """Smoothed random walk ("heat" 0-1) as the base for fire and candle."""

    low = 0.0  # lowest random target
    smoothing = 0.05  # phase units; smaller = more nervous

    def __init__(self, base_hs=None, seed=None):
        super().__init__(base_hs, seed)
        self.heat = 0.7

    def _advance(self, step: float) -> float:
        target = self.low + (1 - self.low) * self.rng.random()
        alpha = 1 - math.exp(-max(step, 0.0) / self.smoothing)
        self.heat += (target - self.heat) * alpha
        return self.heat


class Fire(_Flicker):
    """Flickering red, orange and yellow."""

    key, name, period, interval = "fire", "Fire", 10.0, 0.5
    smoothing = 0.05

    def frame(self, phase, step):
        heat = self._advance(step)
        return _frame(5 + 30 * heat, 100, 0.45 + 0.55 * heat)


class Candle(_Flicker):
    """Warm, calm flicker with an occasional dip, like a candle in a draft."""

    key, name, period, interval = "candle", "Candle", 20.0, 0.5
    low = 0.5
    smoothing = 0.03

    def frame(self, phase, step):
        heat = self._advance(step)
        bri = 0.55 + 0.35 * heat
        if self.rng.random() < 0.05:
            bri *= 0.7
        return _frame(28 + 6 * heat, 90, bri)


class Sunset(Effect):
    """Slowly drifts between pink, red and orange."""

    key, name, period, interval = "sunset", "Sunset", 120.0, 1.0

    def frame(self, phase, step):
        share = _triangle(phase)  # 0 = pink, 1 = orange
        return _frame(345 + 50 * share, 100, 0.65 + 0.35 * share)


class Aurora(Effect):
    """Northern lights: green, turquoise and purple waves."""

    key, name, period, interval = "aurora", "Aurora", 40.0, 1.0

    def frame(self, phase, step):
        hue = 190 + 70 * math.sin(TAU * phase) + 20 * math.sin(TAU * 2.3 * phase + 1)
        sat = 85 + 15 * math.sin(TAU * 0.7 * phase)
        bri = 0.6 + 0.4 * (0.5 + 0.5 * math.sin(TAU * 1.6 * phase))
        return _frame(hue, sat, bri)


class Breathe(Effect):
    """Keeps the current color and slowly fades it in and out."""

    key, name, period, interval = "breathe", "Breathe", 6.0, 0.5

    def frame(self, phase, step):
        bri = 0.15 + 0.85 * (0.5 - 0.5 * math.cos(TAU * phase))
        return _frame(self.base_hue, self.base_saturation, bri)


class Party(Effect):
    """Jumps to a new, clearly different color four times per cycle."""

    key, name, period, interval = "party", "Party", 4.0, 0.5

    def __init__(self, base_hs=None, seed=None):
        super().__init__(base_hs, seed)
        self._beat = None
        self._hue = self.rng.uniform(0, 360)

    def frame(self, phase, step):
        beat = math.floor(phase * 4)
        if beat != self._beat:
            self._beat = beat
            # at least 90 degrees away from the previous color
            self._hue = (self._hue + self.rng.uniform(90, 270)) % 360
        return _frame(self._hue, 100, 1.0)


EFFECTS: dict[str, type[Effect]] = {
    cls.key: cls for cls in (Rainbow, Water, Fire, Candle, Sunset, Aurora, Breathe, Party)
}
NAMES: dict[str, str] = {cls.name: key for key, cls in EFFECTS.items()}  # display name -> key

DEFAULT_SPEED = 100.0  # percent
MIN_SPEED = 25.0
MAX_SPEED = 400.0


def create(
    key: str, base_hs: tuple[float, float] | None = None, seed: int | None = None
) -> Effect:
    """Create an effect by key (see EFFECTS); raises KeyError for unknown keys."""
    return EFFECTS[key](base_hs, seed)
