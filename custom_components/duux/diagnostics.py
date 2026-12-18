"""Support for privacy-conscious Duux diagnostics."""

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import UpdateFailed

from .const import DOMAIN

# Users may share diagnostics in public issues. Redacting a few known keys
# left names and newly added cloud fields in the export. Keep only the model,
# connection details and numeric readings needed to troubleshoot a device.
_STATE_FIELDS = {
    "power", "sp", "temp", "heatin", "mode", "hum", "lock", "sleep", "dry",
    "laundr", "fan", "timer", "speed", "night", "ion", "ppm", "tvoc",
    "filter", "aq", "timerr", "err", "swing", "tilt", "horosc",
}


def _numeric_state(value: Any) -> bool:
    """Allow numeric readings (including short integer strings) and null."""
    return (
        value is None
        or isinstance(value, (bool, int, float))
        or (isinstance(value, str) and len(value) <= 6 and value.isdecimal())
    )


def _device_diagnostics(device: dict[str, Any]) -> dict[str, Any]:
    """Return allowlisted model identifiers and state, without account data."""
    result = {
        "sensorTypeId": (
            device.get("sensorTypeId")
            if type(device.get("sensorTypeId")) is int else None
        ),
        "online": device.get("online") is True,
    }
    conn = device.get("connectionType")
    if conn in ("mqtt", "tcp"):
        result["connectionType"] = conn
    sensor_type = device.get("sensorType") or {}
    if isinstance(sensor_type, dict) and type(sensor_type.get("type")) is int:
        result["sensorType"] = {"type": sensor_type["type"]}
    latest = device.get("latestData") or {}
    data = latest.get("fullData") if isinstance(latest, dict) else None
    if isinstance(data, dict):
        result["latestData"] = {"fullData": {
            key: value for key, value in data.items()
            if key in _STATE_FIELDS and _numeric_state(value)
        }}
    return result


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> list[dict[str, Any]]:
    """Return diagnostics for all Duux devices without raw identifiers."""
    api = hass.data[DOMAIN][entry.entry_id]["api"]

    try:
        data = await hass.async_add_executor_job(api.get_devices)
        return [_device_diagnostics(device) for device in data]
    except Exception:
        raise UpdateFailed("Error retrieving Duux diagnostics") from None
