"""Bridge connectivity."""

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity

from .monitor import BridgeEntity, monitor_for


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(
        Connectivity(entry, monitor_for(hass, entry), key)
        for key in ("connected", "imap_available", "smtp_available")
    )


class Connectivity(BridgeEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    @property
    def is_on(self):
        return self.monitor.values.get(self.key)
