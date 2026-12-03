"""Effect selector: off, rainbow, water, fire ..."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import PanelConfigEntry
from .coordinator import PanelCoordinator
from .effects import EFFECTS
from .entity import device_info

OPTION_OFF = "off"


async def async_setup_entry(
    hass: HomeAssistant, entry: PanelConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    if entry.runtime_data.effects is not None:
        async_add_entities([EffectSelect(entry.runtime_data, entry)])


class EffectSelect(CoordinatorEntity[PanelCoordinator], SelectEntity):
    """Off = light returns to its previous setting; any other option runs that effect."""

    _attr_has_entity_name = True
    _attr_translation_key = "effect"
    _attr_icon = "mdi:auto-fix"
    _attr_options = [OPTION_OFF, *EFFECTS]

    def __init__(self, coordinator: PanelCoordinator, entry: PanelConfigEntry) -> None:
        super().__init__(coordinator)
        self._runner = coordinator.effects
        self._attr_unique_id = f"{entry.unique_id}_effect"
        self._attr_device_info = device_info(entry)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._runner.async_add_listener(self.async_write_ha_state))

    @property
    def current_option(self) -> str:
        return self._runner.current or OPTION_OFF

    async def async_select_option(self, option: str) -> None:
        if option == OPTION_OFF:
            await self._runner.async_stop(restore=True)
        else:
            await self._runner.async_start(option)
