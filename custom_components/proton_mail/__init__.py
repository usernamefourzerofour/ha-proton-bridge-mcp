"""Proton Mail via Proton Mail Bridge, with tools for Assist and the MCP server."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import CONF_FROM_ADDRESS, CONF_IMAP_PORT, CONF_SMTP_PORT, DOMAIN
from .llm_api import async_register_llm_api
from .mail import MailAccount

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type ProtonMailConfigEntry = ConfigEntry[MailAccount]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the LLM API once; it serves every loaded account."""
    async_register_llm_api(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ProtonMailConfigEntry) -> bool:
    data = entry.data
    entry.runtime_data = MailAccount(
        host=data[CONF_HOST],
        imap_port=data[CONF_IMAP_PORT],
        smtp_port=data[CONF_SMTP_PORT],
        username=data[CONF_USERNAME],
        password=data[CONF_PASSWORD],
        from_address=data.get(CONF_FROM_ADDRESS, ""),
    )
    # No connection check here: the tools report clearly if Bridge is down, and
    # Home Assistant may start before the add-on.
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ProtonMailConfigEntry) -> bool:
    return True


async def _async_options_updated(hass: HomeAssistant, entry: ProtonMailConfigEntry) -> None:
    # Tools are chosen per call from the options, so nothing needs reloading.
    return None
