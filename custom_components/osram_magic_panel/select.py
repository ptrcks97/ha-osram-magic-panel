"""Select entities: effect (off, rainbow, water, fire ...) and mode (white / color)."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import PanelConfigEntry
from .codec import MODE_COLOR, MODE_WHITE, Command
from .coordinator import PanelCoordinator
from .effects import EFFECTS
from .entity import device_info

OPTION_OFF = "off"
OPTION_WHITE = "white"
OPTION_COLOR = "color"


async def async_setup_entry(
    hass: HomeAssistant, entry: PanelConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    entities: list[SelectEntity] = []
    if coordinator.effects is not None:
        entities.append(EffectSelect(coordinator, entry))

    # The mode selector only makes sense for lights where one channel does both
    # white and color (standard Tuya lights). dp51 panels have separate lights.
    channels = coordinator.scheme.channels(coordinator.data)
    if len(channels) == 1:
        caps = coordinator.scheme.capabilities(channels[0], coordinator.data)
        if caps.color and caps.color_temp:
            entities.append(ModeSelect(coordinator, entry, channels[0]))
    async_add_entities(entities)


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


class ModeSelect(CoordinatorEntity[PanelCoordinator], SelectEntity):
    """Switch between the white LEDs (white mode) and the RGB LEDs (color mode).

    Each mode keeps its own last setting: white mode its color temperature and
    brightness, color mode its color and brightness. Selecting a mode turns the
    light on and ends a running effect.
    """

    _attr_has_entity_name = True
    _attr_translation_key = "mode"
    _attr_icon = "mdi:palette"
    _attr_options = [OPTION_WHITE, OPTION_COLOR]

    def __init__(
        self, coordinator: PanelCoordinator, entry: PanelConfigEntry, channel: str
    ) -> None:
        super().__init__(coordinator)
        self._channel = channel
        self._attr_unique_id = f"{entry.unique_id}_mode"
        self._attr_device_info = device_info(entry)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        runner = self.coordinator.effects
        if runner is not None:
            self.async_on_remove(runner.async_add_listener(self.async_write_ha_state))

    @property
    def current_option(self) -> str | None:
        mode = self.coordinator.scheme.decode(self._channel, self.coordinator.data).color_mode
        if mode == MODE_WHITE:
            return OPTION_WHITE
        if mode == MODE_COLOR:
            return OPTION_COLOR
        return None  # scene mode

    async def async_select_option(self, option: str) -> None:
        runner = self.coordinator.effects
        if runner is not None and runner.channel == self._channel:
            await runner.async_stop(restore=False)
        state = self.coordinator.scheme.decode(self._channel, self.coordinator.data)
        if option == OPTION_WHITE:
            # without brightness the light keeps its white brightness (DP 22)
            cmd = Command(on=True, color_temp_kelvin=state.color_temp_kelvin)
        else:
            # without brightness the light keeps its color brightness (DP 24)
            cmd = Command(on=True, hs_color=state.hs_color)
        values = self.coordinator.scheme.encode(self._channel, self.coordinator.data, cmd)
        await self.coordinator.async_send(values)
