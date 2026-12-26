"""Switches for the on/off settings of an IRSAP radiator."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import IrsapSettingEntity
from .protocol import SETTING_KEY_LOCK, SETTING_WINDOW_DETECTION


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Set up the switches of a config entry."""
    async_add_entities(
        [
            IrsapSwitch(entry.runtime_data, "window_detection", SETTING_WINDOW_DETECTION),
            IrsapSwitch(entry.runtime_data, "key_lock", SETTING_KEY_LOCK),
        ]
    )


class IrsapSwitch(IrsapSettingEntity, SwitchEntity):
    """An on/off setting."""

    @property
    def is_on(self) -> bool | None:
        return None if not self._value else self._value != b"\x00"

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_change(b"\x01")

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_change(b"\x00")
