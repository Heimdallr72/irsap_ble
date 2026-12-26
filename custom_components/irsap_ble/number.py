"""Temperature sensor offset of an IRSAP radiator."""
from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import IrsapSettingEntity
from .protocol import SETTING_TEMP_OFFSET, decode_offset, encode_offset


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Set up the number of a config entry."""
    async_add_entities([IrsapOffset(entry.runtime_data, "temperature_offset", SETTING_TEMP_OFFSET)])


class IrsapOffset(IrsapSettingEntity, NumberEntity):
    """Correction added to the measured temperature."""

    # No temperature device class: this is a difference, it must not be converted like a temperature
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_native_min_value = -5.0
    _attr_native_max_value = 5.0
    _attr_native_step = 0.5
    _attr_mode = NumberMode.BOX

    @property
    def native_value(self) -> float | None:
        return None if not self._value else decode_offset(self._value)

    async def async_set_native_value(self, value: float) -> None:
        await self._async_change(encode_offset(value))
