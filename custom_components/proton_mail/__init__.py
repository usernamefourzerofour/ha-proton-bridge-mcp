"""Proton Mail via Proton Mail Bridge, with tools for Assist and the MCP server."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers import config_validation as cv

from .const import CONF_FROM_ADDRESS, CONF_IMAP_PORT, CONF_PAIRING, CONF_PIN, CONF_SMTP_PORT, DOMAIN
from .llm_api import async_register_llm_api
from .mail import MailAccount
from .monitor import Monitor

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type ProtonMailConfigEntry = ConfigEntry[MailAccount]


PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ProtonMailConfigEntry) -> bool:
    data = entry.data
    if not data.get(CONF_PIN):
        raise ConfigEntryError(
            "Reconfigure Proton Mail with the SHA-256 fingerprint from the Bridge add-on log"
        )
    entry.runtime_data = MailAccount(
        pairing=data.get(CONF_PAIRING, ""),
        pin=data[CONF_PIN],
        host=data[CONF_HOST],
        imap_port=data[CONF_IMAP_PORT],
        smtp_port=data[CONF_SMTP_PORT],
        username=data[CONF_USERNAME],
        password=data[CONF_PASSWORD],
        from_address=data.get(CONF_FROM_ADDRESS, ""),
    )
    state = hass.data.setdefault(DOMAIN, {})
    monitor = Monitor(hass, entry)
    state[entry.entry_id] = monitor
    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        if "unregister" not in state:
            state["unregister"] = async_register_llm_api(hass)
        monitor.start()
    except BaseException:
        state.pop(entry.entry_id, None)
        raise
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ProtonMailConfigEntry) -> bool:
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    state = hass.data[DOMAIN]
    state.pop(entry.entry_id).stop()
    if list(state) == ["unregister"]:
        state.pop("unregister")()
    return True
