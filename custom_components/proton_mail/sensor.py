"""Bridge diagnostics."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity

from .monitor import BridgeEntity, monitor_for


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(
        Diagnostic(entry, monitor_for(hass, entry), key)
        for key in ("version", "last_success", "last_error")
    )


class Diagnostic(BridgeEntity, SensorEntity):
    def __init__(self, entry, monitor, key):
        super().__init__(entry, monitor, key)
        if key == "last_success":
            self._attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self):
        return self.monitor.values.get(self.key)
