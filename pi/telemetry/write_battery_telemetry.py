import json
import os
import time
from datetime import datetime, timezone

import board
import adafruit_ina260


TELEMETRY_FILE = "/var/www/html/data/telemetry.json"

# Your sign convention:
# negative current = charging battery from solar
CHARGING_CURRENT_THRESHOLD_MA = -20.0

# Small deadband to avoid flickering around zero
IDLE_CURRENT_THRESHOLD_MA = 20.0


def voltage_status(voltage):
    if voltage >= 4.20:
        return {
            "label": "FULL",
            "detail": "4.20 V full",
            "level": "full"
        }
    elif voltage >= 3.70:
        return {
            "label": "NOMINAL",
            "detail": "3.70 V nominal-ish",
            "level": "nominal"
        }
    elif voltage >= 3.40:
        return {
            "label": "GETTING LOW",
            "detail": "3.40 V getting low",
            "level": "low"
        }
    elif voltage >= 3.20:
        return {
            "label": "VERY LOW",
            "detail": "3.20 V very low under light load",
            "level": "very_low"
        }
    elif voltage >= 3.00:
        return {
            "label": "CRITICAL",
            "detail": "3.00 V stop / protect battery",
            "level": "critical"
        }
    else:
        return {
            "label": "STOP",
            "detail": "Below 3.00 V - protect battery",
            "level": "stop"
        }


def charge_status(current_ma):
    if current_ma < CHARGING_CURRENT_THRESHOLD_MA:
        return {
            "label": "CHARGING",
            "detail": "Solar appears to be charging the battery",
            "is_charging": True
        }
    elif abs(current_ma) <= IDLE_CURRENT_THRESHOLD_MA:
        return {
            "label": "IDLE",
            "detail": "Battery current near zero",
            "is_charging": False
        }
    else:
        return {
            "label": "DISCHARGING",
            "detail": "Battery is powering the system",
            "is_charging": False
        }


i2c = board.I2C()
ina260 = adafruit_ina260.INA260(i2c)

while True:
    try:
        voltage = float(ina260.voltage)
        current_ma = float(ina260.current)
        power_mw = float(ina260.power)

        v_status = voltage_status(voltage)
        c_status = charge_status(current_ma)

        data = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "voltage_v": round(voltage, 3),
            "current_ma": round(current_ma, 1),
            "power_w": round(power_mw / 1000.0, 3),
            "voltage_status": v_status,
            "charge_status": c_status
        }

    except Exception as e:
        data = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "error": str(e)
        }

    with open(TELEMETRY_FILE + ".tmp", "w") as f:
        json.dump(data, f)
    os.replace(TELEMETRY_FILE + ".tmp", TELEMETRY_FILE)

    time.sleep(5)
