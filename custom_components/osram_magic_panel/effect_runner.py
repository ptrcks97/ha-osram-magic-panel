"""Runs software effects (see effects.py) on one light channel as a background task.

The channel's state is saved when an effect starts and restored when effects are
switched off. Switching from one effect to another keeps the saved state. If the
light is operated manually while an effect is running (color, brightness, off ...),
the effect ends and the new setting stays.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Callable
from typing import TYPE_CHECKING

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError

from .codec import MODE_COLOR, ChannelState, Command
from .effects import DEFAULT_SPEED, EFFECTS, Effect, create

if TYPE_CHECKING:
    from .coordinator import PanelCoordinator

_LOGGER = logging.getLogger(__name__)

MIN_INTERVAL = 0.5  # never send faster than this, Tuya devices cannot take much more
MAX_ERRORS = 5  # consecutive errors after which the effect is stopped


class EffectRunner:
    """Background task running one effect at a time on a channel."""

    def __init__(
        self, hass: HomeAssistant, coordinator: PanelCoordinator, channel: str
    ) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self.channel = channel
        self.speed = DEFAULT_SPEED  # percent
        self.effect: str | None = None  # key of the running effect
        self._task: asyncio.Task | None = None
        self._previous: ChannelState | None = None
        self._listeners: list[Callable[[], None]] = []

    # -- state --------------------------------------------------------------
    @property
    def active(self) -> bool:
        return self._task is not None and not self._task.done()

    @property
    def current(self) -> str | None:
        """Key of the running effect, or None."""
        return self.effect if self.active else None

    @callback
    def async_add_listener(self, update: Callable[[], None]) -> Callable[[], None]:
        """Register a callback that runs whenever an effect starts or stops."""
        self._listeners.append(update)
        return lambda: self._listeners.remove(update)

    @callback
    def _notify(self) -> None:
        for update in list(self._listeners):
            update()

    # -- control ------------------------------------------------------------
    async def async_start(self, key: str) -> None:
        if key not in EFFECTS:
            raise ValueError(f"Unknown effect: {key}")
        if self.current == key:
            return
        if self.active:
            await self._cancel_task()  # switch effects, keep the saved state
        else:
            self._previous = self.coordinator.scheme.decode(
                self.channel, self.coordinator.data
            )
        prev = self._previous
        base_hs = prev.hs_color if prev and prev.color_mode == MODE_COLOR else None
        # Keep the light's brightness if it was on, otherwise use full brightness.
        brightness = prev.brightness if prev and prev.is_on and prev.brightness else 255
        self.effect = key
        self._task = self.hass.async_create_background_task(
            self._run(create(key, base_hs), brightness),
            name=f"{self.coordinator.name}_effect_{key}",
        )
        self._notify()

    async def async_stop(self, restore: bool = True) -> None:
        """Stop the effect; with restore=True the state from before is sent back."""
        if not self.active:
            return
        await self._cancel_task()
        previous, self._previous = self._previous, None
        self.effect = None
        self._notify()
        if restore and previous is not None:
            await self.coordinator.async_send(self._restore_values(previous))

    @callback
    def async_cancel(self) -> None:
        """On unload: stop only, do not send anything."""
        if self._task is not None:
            self._task.cancel()
            self._task = None

    # -- internals ----------------------------------------------------------
    async def _cancel_task(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    def _restore_values(self, prev: ChannelState) -> dict:
        if not prev.is_on:
            cmd = Command(on=False)
        elif prev.color_mode == MODE_COLOR or prev.color_temp_kelvin is None:
            cmd = Command(on=True, brightness=prev.brightness, hs_color=prev.hs_color)
        else:
            cmd = Command(
                on=True, brightness=prev.brightness, color_temp_kelvin=prev.color_temp_kelvin
            )
        return self.coordinator.scheme.encode(self.channel, self.coordinator.data, cmd)

    async def _run(self, effect: Effect, brightness: int) -> None:
        interval = max(MIN_INTERVAL, effect.interval)
        phase = 0.0
        last = time.monotonic()
        errors = 0
        while True:
            now = time.monotonic()
            # Advance the phase instead of deriving it from the start time, so the
            # effect does not jump when the speed is changed while running.
            step = (now - last) * (self.speed / 100.0) / effect.period
            phase += step
            last = now
            frame = effect.frame(phase, step)
            cmd = Command(
                on=True,
                brightness=max(1, round(brightness * frame.brightness)),
                hs_color=(frame.hue, frame.saturation),
            )
            values = self.coordinator.scheme.encode(self.channel, self.coordinator.data, cmd)
            try:
                await self.coordinator.async_send(values)
            except HomeAssistantError as err:
                errors += 1
                _LOGGER.warning("Effect %s: %s (%d consecutive errors)", effect.key, err, errors)
                if errors >= MAX_ERRORS:
                    _LOGGER.error("Effect %s stopped, the light does not respond", effect.key)
                    self._task = None
                    self._previous = None
                    self.effect = None
                    self._notify()
                    return
            else:
                errors = 0
            await asyncio.sleep(max(0.1, interval - (time.monotonic() - now)))
