"""Thin, blocking wrapper around tinytuya (call from an executor thread)."""

from __future__ import annotations

import logging
import threading
from typing import Any

_LOGGER = logging.getLogger(__name__)

PROBE_VERSIONS = ("3.5", "3.4", "3.3", "3.1")


class TuyaDeviceError(Exception):
    """Raised when the device cannot be reached or rejects a request."""


class TuyaLight:
    """Local Tuya connection to one light."""

    def __init__(self, device_id: str, host: str, local_key: str, version: str) -> None:
        self.device_id = device_id
        self.host = host
        self.local_key = local_key
        self.version = version
        self._lock = threading.Lock()
        self._dev = None

    def _device(self):
        if self._dev is None:
            import tinytuya  # imported lazily: installed by HA from manifest

            dev = tinytuya.Device(
                self.device_id,
                address=self.host,
                local_key=self.local_key,
                version=float(self.version),
            )
            dev.set_socketTimeout(5)
            dev.set_socketRetryLimit(2)
            dev.set_socketPersistent(False)
            self._dev = dev
        return self._dev

    @staticmethod
    def _check(result: Any) -> dict[str, Any]:
        if isinstance(result, dict) and "Error" in result:
            raise TuyaDeviceError(f"{result.get('Error')} ({result.get('Err')})")
        if isinstance(result, dict):
            return result.get("dps") or {}
        return {}

    def status(self) -> dict[str, Any]:
        with self._lock:
            try:
                result = self._device().status()
            except TuyaDeviceError:
                raise
            except Exception as err:  # tinytuya raises many different things
                self._dev = None
                raise TuyaDeviceError(str(err)) from err
            dps = self._check(result)
            if not dps:
                raise TuyaDeviceError("Device returned no datapoints")
            return {str(k): v for k, v in dps.items()}

    def set_values(self, values: dict[str, Any]) -> dict[str, Any]:
        _LOGGER.debug("Sending to %s: %s", self.device_id, values)
        with self._lock:
            try:
                result = self._device().set_multiple_values(
                    {str(k): v for k, v in values.items()}
                )
            except Exception as err:
                self._dev = None
                raise TuyaDeviceError(str(err)) from err
            dps = self._check(result)
            return {str(k): v for k, v in dps.items()}


def probe(device_id: str, host: str, local_key: str, version: str) -> tuple[str, dict]:
    """Connect and return (working protocol version, dps). Blocking."""
    versions = PROBE_VERSIONS if version in ("auto", "", None) else (version,)
    last: Exception | None = None
    for ver in versions:
        light = TuyaLight(device_id, host, local_key, ver)
        try:
            return ver, light.status()
        except TuyaDeviceError as err:
            _LOGGER.debug("Protokoll %s fehlgeschlagen: %s", ver, err)
            last = err
    raise TuyaDeviceError(str(last) if last else "No connection")
