"""Shared health checks. Never put mail data or exception messages in states."""

import asyncio
from datetime import timedelta

from homeassistant.helpers.entity import Entity, EntityCategory
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from . import mail
from .const import DOMAIN


def monitor_for(hass, entry):
    return hass.data[DOMAIN][entry.entry_id]


class Monitor:
    def __init__(self, hass, entry):
        self.hass = hass
        self.entry = entry
        self.limit = asyncio.Semaphore(3)
        self.values = {}
        self.listeners = set()
        self.running = False
        self.closed = False

    def start(self):
        self.cancel = async_track_time_interval(self.hass, self.refresh, timedelta(minutes=2))

    def stop(self):
        self.closed = True
        self.cancel()

    def notify(self):
        if not self.closed:
            for listener in tuple(self.listeners):
                listener()

    def record(self, error):
        if error:
            self.values["last_error"] = error
        else:
            self.values["last_success"] = dt_util.utcnow()
        self.notify()

    async def refresh(self, _now):
        if self.running or self.closed:
            return
        self.running = True
        try:
            async with self.limit:
                if self.closed:
                    return
                result = await self.hass.async_add_executor_job(
                    mail.health, self.entry.runtime_data
                )
                self.values.update(result)
                self.notify()
        finally:
            self.running = False


class BridgeEntity(Entity):
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_has_entity_name = True

    def __init__(self, entry, monitor, key):
        self.monitor = monitor
        self.key = key
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": f"Proton Bridge {entry.title}",
            "manufacturer": "Proton",
        }

    async def async_added_to_hass(self):
        self.monitor.listeners.add(self.async_write_ha_state)
        self.async_on_remove(lambda: self.monitor.listeners.discard(self.async_write_ha_state))
