"""Tests for the shared configuration (run with: pytest tests)."""

import importlib.util
import pathlib
import sys

import pytest

_PATH = (
    pathlib.Path(__file__).parent.parent
    / "custom_components"
    / "osram_magic_panel"
    / "settings.py"
)
_spec = importlib.util.spec_from_file_location("settings", _PATH)
settings = importlib.util.module_from_spec(_spec)
sys.modules["settings"] = settings
_spec.loader.exec_module(settings)

PanelConfig = settings.PanelConfig


def test_env_file_parsing(tmp_path):
    env = tmp_path / ".env"
    env.write_text(
        "# comment\n"
        "OSRAM_HOST=10.0.0.5\n"
        "export OSRAM_DEVICE_ID = abc123\n"
        "OSRAM_LOCAL_KEY='k#ey with # hash'\n"
        "OSRAM_KELVIN_MIN=3000   # warmer\n"
        "OTHER=ignored\n",
        encoding="utf-8",
    )
    cfg = PanelConfig.from_env(env, environ={})
    assert cfg.host == "10.0.0.5"
    assert cfg.device_id == "abc123"
    assert cfg.local_key == "k#ey with # hash"
    assert cfg.kelvin_min == 3000
    assert cfg.kelvin_max == 6500  # default


def test_environment_overrides_env_file(tmp_path):
    env = tmp_path / ".env"
    env.write_text("OSRAM_HOST=10.0.0.5\nOSRAM_SCAN_INTERVAL=30\n", encoding="utf-8")
    cfg = PanelConfig.from_env(env, environ={"OSRAM_HOST": "10.0.0.9"})
    assert cfg.host == "10.0.0.9"
    assert cfg.scan_interval == 30


def test_overrides_win_and_empty_values_are_ignored():
    base = PanelConfig(host="a", device_id="id", local_key="key")
    cfg = base.merged({"host": "b", "local_key": "", "device_id": None, "unknown": 1})
    assert cfg.host == "b"
    assert cfg.local_key == "key"
    assert cfg.device_id == "id"


def test_home_assistant_style_entry():
    data = {"host": "1.2.3.4", "device_id": "id", "local_key": "k", "protocol_version": "3.4"}
    options = {"scheme": "dp51", "kelvin_min": 2200, "kelvin_max": 6500, "scan_interval": 20}
    cfg = PanelConfig().merged(data, options).validate()
    assert cfg.protocol_version == "3.4"
    assert cfg.scheme == "dp51"
    assert cfg.kelvin_min == 2200
    assert cfg.scan_interval == 20


def test_validate_reports_missing_and_invalid():
    with pytest.raises(settings.ConfigError) as exc:
        PanelConfig(kelvin_min=7000, kelvin_max=6500).validate()
    msg = str(exc.value)
    assert "OSRAM_HOST" in msg and "OSRAM_LOCAL_KEY" in msg and "color temperature" in msg


def test_invalid_int_raises_config_error():
    with pytest.raises(settings.ConfigError):
        PanelConfig().merged({"kelvin_min": "warm"})


def test_redacted_hides_key():
    assert "secretkey" not in str(PanelConfig(local_key="secretkey").redacted())
