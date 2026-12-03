"""Color gradient: continuously cycles the hue of the color channel until stopped.

The channel's state is saved when the gradient starts and restored when it is
switched off. If the color light is operated manually while the gradient is
running (color, brightness, off ...), the gradient ends and the new setting stays.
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

from .codec import MODE_COLOR, ChannelState, Command, gradient_hue

if TYPE_CHECKING:
    from .coordinator import PanelCoordinator

_LOGGER = logging.getLogger(__name__)

DEFAULT_DURATION = 60.0  # seconds per cycle through the color wheel
MIN_DURATION = 5.0
MAX_DURATION = 600.0
INTERVAL = 1.0  # seconds between two commands (Tuya devices cannot take much more)
MAX_ERRORS = 5  # consecutive errors after which the gradient is stopped


class GradientRunner:
    """Background task running the color gradient of one channel."""

    def __init__(
        self, hass: HomeAssistant, coordinator: PanelCoordinator, channel: str
    ) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self.channel = channel
        self.duration = DEFAULT_DURATION
        self._task: asyncio.Task | None = None
        self._previous: ChannelState | None = None
        self._listeners: list[Callable[[], None]] = []

    # -- state --------------------------------------------------------------
    @property
    def active(self) -> bool:
        return self._task is not None and not self._task.done()

    @callback
    def async_add_listener(self, update: Callable[[], None]) -> Callable[[], None]:
        """Register a callback that runs on start/stop (used by the switch)."""
        self._listeners.append(update)
        return lambda: self._listeners.remove(update)

    @callback
    def _notify(self) -> None:
        for update in list(self._listeners):
            update()

    # -- control ------------------------------------------------------------
    async def async_start(self) -> None:
        if self.active:
            return
        self._previous = self.coordinator.scheme.decode(self.channel, self.coordinator.data)
        self._task = self.hass.async_create_background_task(
            self._run(), name=f"{self.coordinator.name}_gradient"
        )
        self._notify()

    async def async_stop(self, restore: bool = True) -> None:
        """Stop the gradient; with restore=True the previous state is sent back."""
        if not self.active:
            return
        task, self._task = self._task, None
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        previous, self._previous = self._previous, None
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

    async def _run(self) -> None:
        prev = self._previous
        # Keep the color light's brightness if it was on, otherwise use full brightness.
        brightness = prev.brightness if prev and prev.is_on and prev.brightness else 255
        phase = 0.0
        last = time.monotonic()
        errors = 0
        while True:
            now = time.monotonic()
            # Advance the phase instead of deriving it from the start time, so the
            # color does not jump when the duration is changed while running.
            phase = (phase + (now - last) / self.duration) % 1.0
            last = now
            cmd = Command(on=True, brightness=brightness, hs_color=(gradient_hue(phase), 100.0))
            values = self.coordinator.scheme.encode(self.channel, self.coordinator.data, cmd)
            try:
                await self.coordinator.async_send(values)
            except HomeAssistantError as err:
                errors += 1
                _LOGGER.warning("Color gradient: %s (%d consecutive errors)", err, errors)
                if errors >= MAX_ERRORS:
                    _LOGGER.error("Color gradient stopped, the light does not respond")
                    self._task = None
                    self._previous = None
                    self._notify()
                    return
            else:
                errors = 0
            await asyncio.sleep(max(0.1, INTERVAL - (time.monotonic() - now)))
