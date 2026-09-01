"""Constants for Birdwatch."""
from logging import getLogger

DOMAIN = "birdwatch"
PLATFORMS = ["sensor", "binary_sensor", "camera"]
CONF_API_KEY = "api_key"
DEFAULT_SCAN_INTERVAL = 30
LOGGER = getLogger(__package__)
