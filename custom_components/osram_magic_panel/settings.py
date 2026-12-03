"""Shared configuration for local use (CLI) and Home Assistant.

Pure Python without Home Assistant imports, so ``panel_cli.py`` can load it.

Values are resolved in layers, later layers win::

    defaults  ->  .env file  ->  environment variables  ->  overrides

* Locally, the overrides are the command line arguments.
* Home Assistant never reads a ``.env`` file: its overrides are the config
  entry's ``data`` and ``options`` (setup dialog and "Configure").

Field names match the keys Home Assistant stores in the config entry
(``host``, ``device_id``, ``local_key`` ...). As environment variables they are
upper-cased and prefixed with ``OSRAM_``, e.g. ``OSRAM_LOCAL_KEY``.
"""

from __future__ import annotations

import os
import pathlib
from collections.abc import Mapping
from dataclasses import asdict, dataclass, fields
from typing import Any

ENV_PREFIX = "OSRAM_"
ENV_FILE = ".env"

PROTOCOLS = ("auto", "3.5", "3.4", "3.3", "3.1")
KELVIN_LIMITS = (1000, 10000)
SCAN_INTERVAL_LIMITS = (5, 300)


class ConfigError(ValueError):
    """Incomplete or invalid configuration."""


@dataclass(frozen=True)
class PanelConfig:
    """All settings for one light."""

    host: str = ""
    device_id: str = ""
    local_key: str = ""
    protocol_version: str = "auto"
    scheme: str = "auto"
    kelvin_min: int = 2700
    kelvin_max: int = 6500
    scan_interval: int = 15
    name: str = "Osram Panel"

    # -- merging ------------------------------------------------------------
    def merged(self, *overrides: Mapping[str, Any] | None) -> PanelConfig:
        """Return a new config with the overrides applied on top of this one.

        Unknown keys, ``None`` and empty strings are ignored, so that e.g.
        CLI arguments that were not given do not overwrite anything.
        """
        values = asdict(self)
        types = {f.name: f.type for f in fields(self)}
        for override in overrides:
            for key, value in (override or {}).items():
                if key not in values or value is None:
                    continue
                if isinstance(value, str):
                    value = value.strip()
                    if value == "":
                        continue
                values[key] = _coerce(key, value, types[key])
        return PanelConfig(**values)

    @classmethod
    def from_env(
        cls,
        env_file: str | os.PathLike[str] | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> PanelConfig:
        """Defaults, overridden by the ``.env`` file and then by environment variables."""
        environ = os.environ if environ is None else environ
        file_values = read_env_file(env_file) if env_file else {}
        return cls().merged(_strip_prefix(file_values), _strip_prefix(environ))

    # -- validation ---------------------------------------------------------
    def validate(self, *, require_credentials: bool = True) -> PanelConfig:
        """Raise ``ConfigError`` listing every problem found; return self otherwise."""
        problems: list[str] = []
        if require_credentials:
            for key in ("host", "device_id", "local_key"):
                if not getattr(self, key):
                    problems.append(f"{key} is missing ({ENV_PREFIX}{key.upper()})")
        if self.protocol_version not in PROTOCOLS:
            problems.append(
                f"protocol_version {self.protocol_version!r} is invalid, "
                f"allowed: {', '.join(PROTOCOLS)}"
            )
        lo, hi = KELVIN_LIMITS
        if not (lo <= self.kelvin_min < self.kelvin_max <= hi):
            problems.append(
                f"color temperature range {self.kelvin_min}-{self.kelvin_max} K is invalid "
                f"(min < max, both within {lo}-{hi})"
            )
        lo, hi = SCAN_INTERVAL_LIMITS
        if not lo <= self.scan_interval <= hi:
            problems.append(f"scan_interval {self.scan_interval} s is invalid ({lo}-{hi})")
        if problems:
            raise ConfigError("; ".join(problems))
        return self

    def redacted(self) -> dict[str, Any]:
        """For logs and output: the local key is only partially shown."""
        data = asdict(self)
        if self.local_key:
            data["local_key"] = self.local_key[:2] + "..." + self.local_key[-2:]
        return data


# -- .env ---------------------------------------------------------------------
def find_env_file(*candidates: str | os.PathLike[str] | None) -> pathlib.Path | None:
    """First existing file among the candidates (``None`` entries are skipped)."""
    for candidate in candidates:
        if candidate and pathlib.Path(candidate).is_file():
            return pathlib.Path(candidate)
    return None


def read_env_file(path: str | os.PathLike[str]) -> dict[str, str]:
    """Minimal ``.env`` parser (``KEY=VALUE``, ``#`` comments, ``export``, quotes).

    Deliberately without python-dotenv to avoid an extra dependency. No variable
    expansion takes place, so ``$`` and ``@`` in values are kept as they are.
    """
    result: dict[str, str] = {}
    for raw in pathlib.Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export ") :].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        result[key] = value
    return result


def _strip_prefix(env: Mapping[str, str]) -> dict[str, str]:
    return {
        key[len(ENV_PREFIX) :].lower(): value
        for key, value in env.items()
        if key.startswith(ENV_PREFIX)
    }


def _coerce(key: str, value: Any, type_name: Any) -> Any:
    if type_name in (int, "int"):
        try:
            return int(value)
        except (TypeError, ValueError) as err:
            raise ConfigError(f"{key} must be an integer, not {value!r}") from err
    return str(value)
