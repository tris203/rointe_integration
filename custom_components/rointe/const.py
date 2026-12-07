"""Constants for the Rointe Heaters integration."""

import logging

from homeassistant.const import Platform

LOGGER = logging.getLogger(__package__)

DOMAIN = "rointe"
PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.CLIMATE,
    Platform.NUMBER,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.UPDATE,
]
CONF_USERNAME = "rointe_username"
CONF_PASSWORD = "rointe_password"
CONF_INSTALLATION = "rointe_installation"
CONF_API_TYPE = "rointe_api_type"

ROINTE_MANUFACTURER = "Rointe"

ROINTE_SUPPORTED_DEVICES = ["radiator", "towel", "therm", "radiatorb", "acs", "oval_towel"]

API_TYPE_AUTO = "auto"
API_TYPE_ROINTE = "rointe"
API_TYPE_NEXA = "nexa"
API_TYPE_OPTIONS = {
    API_TYPE_AUTO: "Auto (detect)",
    API_TYPE_ROINTE: "Rointe Connect",
    API_TYPE_NEXA: "Nexa",
}

