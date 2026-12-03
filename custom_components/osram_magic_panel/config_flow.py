"""Config flow: manual setup or import of device id / local key from another integration."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .codec import SCHEMES, detect_scheme
from .const import (
    CONF_DEVICE_ID,
    CONF_KELVIN_MAX,
    CONF_KELVIN_MIN,
    CONF_LOCAL_KEY,
    CONF_PROTOCOL,
    CONF_SCAN_INTERVAL,
    CONF_SCHEME,
    DEFAULT_KELVIN_MAX,
    DEFAULT_KELVIN_MIN,
    DEFAULT_NAME,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    IMPORT_DOMAINS,
    PROTOCOL_AUTO,
    PROTOCOLS,
)
from .device import TuyaDeviceError, probe

_LOGGER = logging.getLogger(__name__)


def _first(data: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if data.get(key) not in (None, ""):
            return data[key]
    return None


class PanelConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._prefill: dict[str, Any] = {}

    # -- entry point ----------------------------------------------------------
    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        if self._import_candidates():
            return self.async_show_menu(
                step_id="user", menu_options=["import_existing", "manual"]
            )
        return await self.async_step_manual()

    def _import_candidates(self) -> dict[str, ConfigEntry]:
        found: dict[str, ConfigEntry] = {}
        for domain in IMPORT_DOMAINS:
            for entry in self.hass.config_entries.async_entries(domain):
                if _first(entry.data, "device_id", "id", "dev_id") and _first(
                    entry.data, "local_key", "localkey", "key"
                ):
                    found[entry.entry_id] = entry
        return found

    async def async_step_import_existing(self, user_input=None) -> ConfigFlowResult:
        candidates = self._import_candidates()
        if user_input is not None:
            src = candidates[user_input["entry"]]
            d = src.data
            proto = str(_first(d, "protocol_version", "protocol", "version") or PROTOCOL_AUTO)
            self._prefill = {
                CONF_NAME: src.title,
                CONF_HOST: _first(d, "host", "ip", "address") or "",
                CONF_DEVICE_ID: _first(d, "device_id", "id", "dev_id"),
                CONF_LOCAL_KEY: _first(d, "local_key", "localkey", "key"),
                CONF_PROTOCOL: proto if proto in PROTOCOLS else PROTOCOL_AUTO,
            }
            return await self.async_step_manual()

        options = [
            SelectOptionDict(value=eid, label=f"{e.title} ({e.domain})")
            for eid, e in candidates.items()
        ]
        return self.async_show_form(
            step_id="import_existing",
            data_schema=vol.Schema(
                {
                    vol.Required("entry"): SelectSelector(
                        SelectSelectorConfig(options=options, mode=SelectSelectorMode.LIST)
                    )
                }
            ),
        )

    # -- manual / confirm -----------------------------------------------------
    async def async_step_manual(self, user_input=None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            device_id = user_input[CONF_DEVICE_ID].strip()
            await self.async_set_unique_id(device_id)
            self._abort_if_unique_id_configured()
            try:
                version, dps = await self.hass.async_add_executor_job(
                    probe,
                    device_id,
                    user_input[CONF_HOST].strip(),
                    user_input[CONF_LOCAL_KEY].strip(),
                    user_input[CONF_PROTOCOL],
                )
            except TuyaDeviceError as err:
                _LOGGER.warning("Connection failed: %s", err)
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error")
                errors["base"] = "unknown"
            else:
                _LOGGER.info(
                    "Connected using protocol %s, detected scheme %s, DPs: %s",
                    version,
                    detect_scheme(dps),
                    dps,
                )
                return self.async_create_entry(
                    title=user_input[CONF_NAME],
                    data={
                        CONF_HOST: user_input[CONF_HOST].strip(),
                        CONF_DEVICE_ID: device_id,
                        CONF_LOCAL_KEY: user_input[CONF_LOCAL_KEY].strip(),
                        CONF_PROTOCOL: version,
                    },
                )
            self._prefill = user_input

        p = self._prefill
        schema = vol.Schema(
            {
                vol.Required(CONF_NAME, default=p.get(CONF_NAME, DEFAULT_NAME)): str,
                vol.Required(CONF_HOST, default=p.get(CONF_HOST, "")): str,
                vol.Required(CONF_DEVICE_ID, default=p.get(CONF_DEVICE_ID, "")): str,
                vol.Required(CONF_LOCAL_KEY, default=p.get(CONF_LOCAL_KEY, "")): str,
                vol.Required(
                    CONF_PROTOCOL, default=p.get(CONF_PROTOCOL, PROTOCOL_AUTO)
                ): SelectSelector(SelectSelectorConfig(options=PROTOCOLS)),
            }
        )
        return self.async_show_form(step_id="manual", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return PanelOptionsFlow()


class PanelOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        if user_input is not None:
            if user_input[CONF_KELVIN_MIN] >= user_input[CONF_KELVIN_MAX]:
                return self._form(user_input, {"base": "kelvin_range"})
            return self.async_create_entry(data=user_input)
        return self._form(dict(self.config_entry.options), {})

    def _form(self, current: dict[str, Any], errors: dict[str, str]) -> ConfigFlowResult:
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCHEME, default=current.get(CONF_SCHEME, "auto")
                ): SelectSelector(
                    SelectSelectorConfig(options=SCHEMES, translation_key="scheme")
                ),
                vol.Required(
                    CONF_KELVIN_MIN, default=current.get(CONF_KELVIN_MIN, DEFAULT_KELVIN_MIN)
                ): vol.All(vol.Coerce(int), vol.Range(min=1000, max=10000)),
                vol.Required(
                    CONF_KELVIN_MAX, default=current.get(CONF_KELVIN_MAX, DEFAULT_KELVIN_MAX)
                ): vol.All(vol.Coerce(int), vol.Range(min=1000, max=10000)),
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=current.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                ): vol.All(vol.Coerce(int), vol.Range(min=5, max=300)),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
