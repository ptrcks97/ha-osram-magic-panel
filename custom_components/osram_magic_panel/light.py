"""Light entities: main (white) light and colour light."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_EFFECT,
    ATTR_HS_COLOR,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import PanelConfigEntry
from .codec import CHANNEL_MAIN, MODE_COLOR, Command
from .coordinator import PanelCoordinator
from .effects import EFFECTS, NAMES
from .entity import device_info


async def async_setup_entry(
    hass: HomeAssistant, entry: PanelConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    channels = coordinator.scheme.channels(coordinator.data)
    async_add_entities(
        PanelLight(coordinator, entry, ch, single=len(channels) == 1) for ch in channels
    )


class PanelLight(CoordinatorEntity[PanelCoordinator], LightEntity):
    _attr_has_entity_name = True

    def __init__(
        self, coordinator: PanelCoordinator, entry: PanelConfigEntry, channel: str, single: bool
    ) -> None:
        super().__init__(coordinator)
        self._channel = channel
        self._attr_unique_id = f"{entry.unique_id}_{channel}"
        self._attr_device_info = device_info(entry)
        if single:
            self._attr_name = None  # entity is named after the device
        else:
            self._attr_translation_key = (
                "main_light" if channel == CHANNEL_MAIN else "color_light"
            )

        scheme = coordinator.scheme
        self._attr_min_color_temp_kelvin = scheme.kelvin_min
        self._attr_max_color_temp_kelvin = scheme.kelvin_max

        caps = scheme.capabilities(channel, coordinator.data)
        modes: set[ColorMode] = set()
        if caps.color_temp:
            modes.add(ColorMode.COLOR_TEMP)
        if caps.color:
            modes.add(ColorMode.HS)
        if not modes:
            modes.add(ColorMode.BRIGHTNESS)
        self._attr_supported_color_modes = modes

        # Effect list: the device's own scenes plus the software effects (if they
        # run on this channel).
        runner = coordinator.effects
        self._runner = runner if runner is not None and runner.channel == channel else None
        effect_list = list(caps.effects)
        if self._runner is not None:
            effect_list += [cls.name for cls in EFFECTS.values()]
        if effect_list:
            self._attr_effect_list = effect_list
            self._attr_supported_features = LightEntityFeature.EFFECT

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._runner is not None:
            self.async_on_remove(self._runner.async_add_listener(self.async_write_ha_state))

    # -- state -------------------------------------------------------------
    @property
    def _state(self):
        return self.coordinator.scheme.decode(self._channel, self.coordinator.data)

    @property
    def is_on(self) -> bool:
        return self._state.is_on

    @property
    def brightness(self) -> int | None:
        return self._state.brightness

    @property
    def color_temp_kelvin(self) -> int | None:
        return self._state.color_temp_kelvin

    @property
    def hs_color(self) -> tuple[float, float] | None:
        return self._state.hs_color

    @property
    def effect(self) -> str | None:
        if self._runner is not None and self._runner.current is not None:
            return EFFECTS[self._runner.current].name
        return self._state.effect if self._attr_effect_list else None

    @property
    def color_mode(self) -> ColorMode:
        modes = self._attr_supported_color_modes
        if ColorMode.HS in modes and (
            self._state.color_mode == MODE_COLOR or ColorMode.COLOR_TEMP not in modes
        ):
            return ColorMode.HS
        if ColorMode.COLOR_TEMP in modes:
            return ColorMode.COLOR_TEMP
        return ColorMode.BRIGHTNESS

    # -- commands ----------------------------------------------------------
    async def async_turn_on(self, **kwargs: Any) -> None:
        effect = kwargs.get(ATTR_EFFECT)
        if self._runner is not None and effect in NAMES:
            await self._runner.async_start(NAMES[effect])
            return
        cmd = Command(
            on=True,
            brightness=kwargs.get(ATTR_BRIGHTNESS),
            color_temp_kelvin=kwargs.get(ATTR_COLOR_TEMP_KELVIN),
            hs_color=kwargs.get(ATTR_HS_COLOR),
            effect=kwargs.get(ATTR_EFFECT),
        )
        await self._send(cmd)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._send(Command(on=False))

    async def _send(self, cmd: Command) -> None:
        # Manual control wins: an effect running on this channel is stopped
        # and the new setting stays (no restore).
        if self._runner is not None:
            await self._runner.async_stop(restore=False)
        values = self.coordinator.scheme.encode(
            self._channel, self.coordinator.data, cmd
        )
        await self.coordinator.async_send(values)
