"""Constants for the Stromnetz Graz integration."""
from __future__ import annotations

from datetime import timedelta

DOMAIN = "stromnetzgraz"
API_URL = "https://webportal.stromnetz-graz.at/api/"

# The portal publishes smart-meter data about once a day; four polls a day are plenty.
UPDATE_INTERVAL = timedelta(hours=6)
# Re-fetch this much already imported data on every poll to pick up corrections.
OVERLAP = timedelta(days=3)
# Longest single getMeterReading request.
CHUNK = timedelta(days=31)
# Keep this many days of daily totals in the store.
KEEP_DAYS = 800

CONF_CALIBRATION_READING = "calibration_reading"
CONF_CALIBRATION_DATE = "calibration_date"

STORAGE_VERSION = 1
