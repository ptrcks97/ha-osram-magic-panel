"""Constants for the Osram / Ledvance Magic Panel integration."""

from . import settings as _settings

DOMAIN = "osram_magic_panel"

CONF_DEVICE_ID = "device_id"
CONF_LOCAL_KEY = "local_key"
CONF_PROTOCOL = "protocol_version"
CONF_SCHEME = "scheme"
CONF_KELVIN_MIN = "kelvin_min"
CONF_KELVIN_MAX = "kelvin_max"
CONF_SCAN_INTERVAL = "scan_interval"

PROTOCOL_AUTO = "auto"
PROTOCOLS = list(_settings.PROTOCOLS)

# Defaults come from settings.PanelConfig (shared with panel_cli.py / .env).
_DEFAULTS = _settings.PanelConfig()
DEFAULT_NAME = _DEFAULTS.name
DEFAULT_KELVIN_MIN = _DEFAULTS.kelvin_min
DEFAULT_KELVIN_MAX = _DEFAULTS.kelvin_max
DEFAULT_SCAN_INTERVAL = _DEFAULTS.scan_interval

# Integrations whose config entries may already hold device id / local key.
IMPORT_DOMAINS = ("ledvance", "tuya_local", "localtuya")

SERVICE_SEND_DPS = "send_dps"
