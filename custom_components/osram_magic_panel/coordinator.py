"""Polling coordinator that keeps the last known DP values."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .codec import BaseScheme
from .const import DOMAIN
from .device import TuyaDeviceError, TuyaLight

if TYPE_CHECKING:
    from .effect_runner import EffectRunner

_LOGGER = logging.getLogger(__name__)


class PanelCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetches DPs from the light and sends commands."""

    scheme: BaseScheme
    effects: EffectRunner | None = None  # only if the light supports color

    def __init__(self, hass: HomeAssistant, light: TuyaLight, interval: int) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{light.device_id}",
            update_interval=timedelta(seconds=interval),
        )
        self.light = light

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            dps = await self.hass.async_add_executor_job(self.light.status)
        except TuyaDeviceError as err:
            raise UpdateFailed(f"Light not reachable: {err}") from err
        # Keep DPs that the device only reports on change (e.g. DP 51).
        return {**(self.data or {}), **dps}

    async def async_send(self, values: dict[str, Any]) -> None:
        try:
            reply = await self.hass.async_add_executor_job(self.light.set_values, values)
        except TuyaDeviceError as err:
            raise HomeAssistantError(f"Command to light failed: {err}") from err
        self.async_set_updated_data({**(self.data or {}), **values, **reply})
