"""Effect speed in percent (100 % = each effect's natural speed)."""

from __future__ import annotations

from homeassistant.components.number import NumberMode, RestoreNumber
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import PanelConfigEntry
from .effect_runner import EffectRunner
from .effects import MAX_SPEED, MIN_SPEED
from .entity import device_info


async def async_setup_entry(
    hass: HomeAssistant, entry: PanelConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    runner = entry.runtime_data.effects
    if runner is not None:
        async_add_entities([EffectSpeed(runner, entry)])


class EffectSpeed(RestoreNumber):
    """Restored across restarts; takes effect immediately, even while running."""

    _attr_has_entity_name = True
    _attr_translation_key = "effect_speed"
    _attr_icon = "mdi:speedometer"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.SLIDER
    _attr_native_min_value = MIN_SPEED
    _attr_native_max_value = MAX_SPEED
    _attr_native_step = 5
    _attr_native_unit_of_measurement = PERCENTAGE

    def __init__(self, runner: EffectRunner, entry: PanelConfigEntry) -> None:
        self._runner = runner
        self._attr_unique_id = f"{entry.unique_id}_effect_speed"
        self._attr_device_info = device_info(entry)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        if last is not None and last.native_value is not None:
            self._runner.speed = min(MAX_SPEED, max(MIN_SPEED, float(last.native_value)))

    @property
    def native_value(self) -> float:
        return self._runner.speed

    async def async_set_native_value(self, value: float) -> None:
        self._runner.speed = value
        self.async_write_ha_state()
