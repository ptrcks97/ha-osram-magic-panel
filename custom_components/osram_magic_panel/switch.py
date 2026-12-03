"""Color gradient switch."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import PanelConfigEntry
from .coordinator import PanelCoordinator
from .entity import device_info


async def async_setup_entry(
    hass: HomeAssistant, entry: PanelConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    if entry.runtime_data.gradient is not None:
        async_add_entities([GradientSwitch(entry.runtime_data, entry)])


class GradientSwitch(CoordinatorEntity[PanelCoordinator], SwitchEntity):
    """On = gradient running, off = color light returns to its previous setting."""

    _attr_has_entity_name = True
    _attr_translation_key = "gradient"
    _attr_icon = "mdi:looks"

    def __init__(self, coordinator: PanelCoordinator, entry: PanelConfigEntry) -> None:
        super().__init__(coordinator)
        self._gradient = coordinator.gradient
        self._attr_unique_id = f"{entry.unique_id}_gradient"
        self._attr_device_info = device_info(entry)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._gradient.async_add_listener(self.async_write_ha_state))

    @property
    def is_on(self) -> bool:
        return self._gradient.active

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._gradient.async_start()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._gradient.async_stop(restore=True)
