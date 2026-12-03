"""Diagnostic sensor that exposes the raw Tuya datapoints."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import PanelConfigEntry
from .codec import decode_dp51
from .coordinator import PanelCoordinator
from .entity import device_info


async def async_setup_entry(
    hass: HomeAssistant, entry: PanelConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([RawDpsSensor(entry.runtime_data, entry)])


class RawDpsSensor(CoordinatorEntity[PanelCoordinator], SensorEntity):
    """State = detected DP layout, attributes = all DP values."""

    _attr_has_entity_name = True
    _attr_translation_key = "raw_dps"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = True
    _attr_icon = "mdi:code-json"

    def __init__(self, coordinator: PanelCoordinator, entry: PanelConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.unique_id}_raw_dps"
        self._attr_device_info = device_info(entry)

    @property
    def native_value(self) -> str:
        return self.coordinator.scheme.key

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs: dict[str, Any] = {f"dp_{k}": v for k, v in sorted(
            self.coordinator.data.items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 0
        )}
        rec = decode_dp51(self.coordinator.data.get("51"))
        if rec is not None:
            attrs["dp_51_decoded"] = dict(
                zip(("flags", "hue", "sat", "val", "white_bri", "white_temp"), rec)
            )
        return attrs
