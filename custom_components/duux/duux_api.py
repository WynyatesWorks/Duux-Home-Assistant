# custom_components/duux/duux_api.py

import logging

import requests
from homeassistant.exceptions import HomeAssistantError

from .const import API_BASE_URL, API_COMMANDS, API_LOGIN, API_SENSORS

_LOGGER = logging.getLogger(__name__)

# Connect and read timeouts (seconds) keep a stalled request from tying up
# a Home Assistant worker. A timed-out command may already have reached Duux,
# so we leave retries to the caller.
REQUEST_TIMEOUT = (5, 10)


class DuuxAPI:
    """Class to communicate with Duux API."""

    def __init__(self, email, password):
        """Initialize the API."""
        self.email = email
        self.password = password
        self.token = None
        self.session = requests.Session()

    @staticmethod
    def _check_response(response):
        """Require a direct 2xx response from the configured endpoint.

        Requests can replay a login or command body on a 307/308 redirect.
        Each call disables redirects, and raise_for_status() alone accepts 3xx.
        """
        response.raise_for_status()
        if not 200 <= response.status_code < 300:
            raise HomeAssistantError("Unexpected Duux HTTP response")

    def login(self):
        """Login to Duux API."""
        try:
            response = self.session.post(
                f"{API_BASE_URL}{API_LOGIN}",
                json={"username": self.email, "password": self.password},
                timeout=REQUEST_TIMEOUT,
                allow_redirects=False,
            )
            self._check_response(response)
            data = response.json()
            self.token = data.get("token")
            if self.token:
                self.session.headers.update({"Authorization": f"{self.token}"})
                _LOGGER.info("Successfully logged in to Duux API")
                return True

            _LOGGER.error("No token received from Duux API")
            return False

        except Exception:
            _LOGGER.error("Duux API login failed")
            return False

    def get_devices(self):
        """Return the account's devices, reserving an empty list for an empty account.

        Returning [] on a failed request made a temporary outage look like
        successful discovery with no devices, preventing a setup retry.
        """
        try:
            response = self.session.get(
                f"{API_BASE_URL}{API_SENSORS}",
                timeout=REQUEST_TIMEOUT,
                allow_redirects=False,
            )
            self._check_response(response)
            devices = response.json().get("data")
            if not isinstance(devices, list) or not all(
                isinstance(device, dict) for device in devices
            ):
                raise ValueError("Invalid device list")
            _LOGGER.debug(f"Found {len(devices)} Duux device(s)")
            return devices
        except Exception:
            raise HomeAssistantError("Unable to retrieve Duux devices") from None

    def get_device_status(self, device_id):
        """Merge the current device envelope with its latest readings.

        TCP devices can have null fullData and still report connectivity.
        Keep those fields even without readings, but require an explicit
        online flag so a partial response cannot make controls look available.
        """
        devices = self.get_devices()
        for device in devices:
            if device.get("deviceId") == device_id:
                latest_data = device.get("latestData") or {}
                data = latest_data.get("fullData") or {}
                data_copy = data.copy()
                data_copy["online"] = device.get("online") is True
                data_copy["connectionType"] = device.get("connectionType")
                if "connectionUpdateDate" in device:
                    data_copy["connectionUpdateDate"] = device["connectionUpdateDate"]
                return data_copy
        raise HomeAssistantError("Duux device not found in cloud response")

    def send_command(self, device_mac, command):
        """Return True on acceptance or raise before callers update local state.

        Entity setters used to ignore a False return and publish the requested
        state even on failure. Raising stops those updates and lets Home
        Assistant report the failed action.
        """
        try:
            url = f"{API_BASE_URL}{API_COMMANDS}".replace("{deviceMac}", device_mac)
            response = self.session.post(
                url,
                json={"command": command},
                timeout=REQUEST_TIMEOUT,
                allow_redirects=False,
            )
            self._check_response(response)
            # Some cloud responses include a JSON error despite HTTP success.
            # A body is optional; only explicit rejections are interpreted here.
            try:
                payload = response.json()
            except ValueError:
                payload = None
            if isinstance(payload, dict) and (
                payload.get("errorMessage")
                or payload.get("ok") is False
                or payload.get("success") is False
            ):
                raise HomeAssistantError("Duux cloud rejected command")
            _LOGGER.debug("Duux command accepted by HTTP endpoint")
            return True
        except Exception:
            # Request exceptions can include the device ID in the command URL.
            raise HomeAssistantError("Duux command failed") from None

    def set_power(self, device_mac, power_on):
        """Turn device on or off."""
        value = "01" if power_on else "00"
        return self.send_command(device_mac, f"tune set power {value}")

    def set_temperature(self, device_mac, temperature):
        """Set target temperature (5-36°C)."""
        temp = max(5, min(36, int(temperature)))
        # note: Both temperature for heaters and humidity for de-humidifiers
        #       use 'set-point' (aka 'sp') to track a target value.
        return self.send_command(device_mac, f"tune set sp {temp}")

    def set_fan_speed(self, device_mac, speed):
        """Set fan speed (1-30)."""
        return self.set_speed(device_mac, speed, 1, 30)

    def set_purifier_speed(self, device_mac, speed):
        """Set purifier speed (0=Auto, 1-4=Speed)."""
        return self.set_speed(device_mac, speed, 0, 4)

    def set_speed(self, device_mac, speed, min_speed, max_speed):
        """Set device speed, clamped to [min_speed, max_speed]."""
        speed = max(min_speed, min(max_speed, int(speed)))
        return self.send_command(device_mac, f"tune set speed {speed}")

    def set_humidity(self, device_mac, humidity):
        """Set target humidity (30-80%)."""
        humidity = max(30, min(80, int(humidity)))
        # note: Both temperature for heaters and humidity for de-humidifiers
        #       use 'set-point' (aka 'sp') to track a target value.
        return self.send_command(device_mac, f"tune set sp {humidity}")

    def set_mode(self, device_mac, mode):
        """Set heater mode (1=Low, 2=High, 3=Boost)."""
        mode_val = max(1, min(3, int(mode)))
        return self.send_command(device_mac, f"tune set heating {mode_val}")

    def set_dry_mode(self, device_mac, mode):
        """Set dryer mode (0=Auto, 1=Continuous)."""
        mode_val = max(0, min(1, int(mode)))
        return self.send_command(device_mac, f"tune set mode {mode_val}")

    def set_fan(self, device_mac, mode):
        """Set fan mode (1=Low, 0=High)."""
        mode_val = max(0, min(1, int(mode)))
        return self.send_command(device_mac, f"tune set fan {mode_val}")

    def set_ionizer(self, device_mac, ion_on):
        """Set ionizer on or off."""
        value = "1" if ion_on else "0"
        return self.send_command(device_mac, f"tune set ion {value}")

    def set_night_mode(self, device_mac, night_on):
        """Set night mode."""
        value = "01" if night_on else "00"
        return self.send_command(device_mac, f"tune set night {value}")

    def set_sleep_mode(self, device_mac, sleep_on):
        """Set sleep mode."""
        value = "01" if sleep_on else "00"
        return self.send_command(device_mac, f"tune set sleep {value}")

    def set_lock(self, device_mac, locked):
        """Set child lock."""
        value = 1 if locked else 0
        return self.send_command(device_mac, f"tune set lock {value}")

    def set_cleaning_mode(self, device_mac, cleaning_on):
        """Set self-cleaning mode."""
        value = "01" if cleaning_on else "00"
        return self.send_command(device_mac, f"tune set dry {value}")

    def set_laundry_mode(self, device_mac, laundry_on):
        """Set laundry mode."""
        value = "01" if laundry_on else "00"
        return self.send_command(device_mac, f"tune set laundr {value}")

    def set_timer(self, device_mac, hours):
        """Set timer in hours."""
        value = max(0, min(24, int(hours)))
        return self.send_command(device_mac, f"tune set timer {value}")

    def set_humidifier_mode(self, device_mac, mode):
        """Set humidifier mode (0=Normal, 1=Auto)."""
        mode_val = max(0, min(1, int(mode)))
        return self.send_command(device_mac, f"tune set mode {mode_val}")

    def set_horosc_angle(self, device_mac, value):
        """Set horizontal oscillation (0=off, 1=30°, 2=60°, 3=90°)."""
        value = max(0, min(3, int(value)))
        return self.send_command(device_mac, f"tune set horosc {value}")

    def set_horosc_bool(self, device_mac, value):
        """Set horizontal oscillation (0=off, 1=on)."""
        value = max(0, min(1, int(value)))
        return self.send_command(device_mac, f"tune set horosc {value}")

    def set_verosc(self, device_mac, value):
        """Set vertical oscillation (0=off, 1=45°, 2=100°)."""
        value = max(0, min(2, int(value)))
        return self.send_command(device_mac, f"tune set verosc {value}")

    def set_swing(self, device_mac, value):
        """Set swing level (0=off, 1=30°, 2=60°, 3=90°)."""
        value = max(0, min(3, int(value)))
        return self.send_command(device_mac, f"tune set swing {value}")

    def set_tilt(self, device_mac, value):
        """Set vertical tilt (0=off, 1=45°, 2=100°)."""
        value = max(0, min(2, int(value)))
        return self.send_command(device_mac, f"tune set tilt {value}")

    def set_north_fan_speed(self, device_mac, speed):
        """Set the North AC's fan speed (1=Low, 2=Medium, 3=High). Same
        "tune set fan" command as the heater's set_fan(), but with a
        3-level range instead of binary. Can't reuse that method directly.
        """
        speed = max(1, min(3, int(speed)))
        return self.send_command(device_mac, f"tune set fan {speed}")

    def set_north_mode(self, device_mac, mode):
        """Set the North AC's mode (1=Cool, 3=Dry, 4=Fan-only)."""
        mode = max(1, min(4, int(mode)))
        return self.send_command(device_mac, f"tune set mode {mode}")