"""Osram / Ledvance Magic Panel – local control of Tuya based Osram lights."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ConfigEntryError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.typing import ConfigType

from .codec import make_scheme
from .const import DOMAIN, SERVICE_SEND_DPS
from .coordinator import PanelCoordinator
from .device import TuyaLight
from .gradient import GradientRunner
from .settings import ConfigError, PanelConfig

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.LIGHT, Platform.NUMBER, Platform.SENSOR, Platform.SWITCH]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type PanelConfigEntry = ConfigEntry[PanelCoordinator]

SEND_DPS_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): cv.string,
        vol.Required("dps"): vol.Schema({cv.string: object}),
    }
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the raw DP service (useful for experiments / magic effects)."""

    async def _send_dps(call: ServiceCall) -> None:
        dev = dr.async_get(hass).async_get(call.data["device_id"])
        if dev is None:
            raise ServiceValidationError("Unknown device")
        for entry_id in dev.config_entries:
            entry = hass.config_entries.async_get_entry(entry_id)
            if entry and entry.domain == DOMAIN and hasattr(entry, "runtime_data"):
                values: dict[str, Any] = dict(call.data["dps"])
                await entry.runtime_data.async_send(values)
                return
        raise ServiceValidationError("Device does not belong to this integration")

    hass.services.async_register(DOMAIN, SERVICE_SEND_DPS, _send_dps, SEND_DPS_SCHEMA)
    return True


def config_from_entry(entry: ConfigEntry) -> PanelConfig:
    """Defaults, overridden by entry.data and then entry.options.

    Home Assistant never reads a .env file: the values from the setup dialog
    and "Configure" always take precedence.
    """
    return PanelConfig(name=entry.title).merged(entry.data, entry.options)


async def async_setup_entry(hass: HomeAssistant, entry: PanelConfigEntry) -> bool:
    try:
        cfg = config_from_entry(entry).validate()
    except ConfigError as err:
        raise ConfigEntryError(f"Invalid configuration: {err}") from err

    light = TuyaLight(cfg.device_id, cfg.host, cfg.local_key, cfg.protocol_version)
    coordinator = PanelCoordinator(hass, light, cfg.scan_interval)
    await coordinator.async_config_entry_first_refresh()

    coordinator.scheme = make_scheme(
        cfg.scheme, coordinator.data, cfg.kelvin_min, cfg.kelvin_max
    )
    _LOGGER.debug(
        "%s: scheme %s, DPs %s", entry.title, coordinator.scheme.key, coordinator.data
    )

    # Color gradient on the first channel that supports color (dp51 panels: color light).
    color_channels = [
        ch
        for ch in coordinator.scheme.channels(coordinator.data)
        if coordinator.scheme.capabilities(ch, coordinator.data).color
    ]
    if color_channels:
        coordinator.gradient = GradientRunner(hass, coordinator, color_channels[0])
        entry.async_on_unload(coordinator.gradient.async_cancel)

    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_reload(hass: HomeAssistant, entry: PanelConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: PanelConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
