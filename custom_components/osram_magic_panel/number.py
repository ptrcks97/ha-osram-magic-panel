"""Color gradient duration (seconds per cycle)."""

from __future__ import annotations

from homeassistant.components.number import NumberMode, RestoreNumber
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import PanelConfigEntry
from .entity import device_info
from .gradient import MAX_DURATION, MIN_DURATION, GradientRunner


async def async_setup_entry(
    hass: HomeAssistant, entry: PanelConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    gradient = entry.runtime_data.gradient
    if gradient is not None:
        async_add_entities([GradientDuration(gradient, entry)])


class GradientDuration(RestoreNumber):
    """Restored across restarts; takes effect immediately, even while running."""

    _attr_has_entity_name = True
    _attr_translation_key = "gradient_duration"
    _attr_icon = "mdi:timer-outline"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.SLIDER
    _attr_native_min_value = MIN_DURATION
    _attr_native_max_value = MAX_DURATION
    _attr_native_step = 5
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS

    def __init__(self, gradient: GradientRunner, entry: PanelConfigEntry) -> None:
        self._gradient = gradient
        self._attr_unique_id = f"{entry.unique_id}_gradient_duration"
        self._attr_device_info = device_info(entry)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        if last is not None and last.native_value is not None:
            value = min(MAX_DURATION, max(MIN_DURATION, float(last.native_value)))
            self._gradient.duration = value

    @property
    def native_value(self) -> float:
        return self._gradient.duration

    async def async_set_native_value(self, value: float) -> None:
        self._gradient.duration = value
        self.async_write_ha_state()
