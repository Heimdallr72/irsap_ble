"""Shared parts of the IRSAP entities."""
from __future__ import annotations

from homeassistant.const import EntityCategory
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import IrsapCoordinator


def radiator_device_info(coordinator: IrsapCoordinator) -> DeviceInfo:
    """Device shared by all the entities of a radiator."""
    address = coordinator.radiator.address
    return DeviceInfo(
        identifiers={(DOMAIN, address)},
        connections={(CONNECTION_BLUETOOTH, address)},
        name=coordinator.config_entry.title,
        manufacturer="IRSAP",
        model="Electric radiator (BLE)",
    )


class IrsapSettingEntity(CoordinatorEntity[IrsapCoordinator]):
    """A setting stored in the radiator."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: IrsapCoordinator, name: str, key: tuple[int, int]) -> None:
        super().__init__(coordinator)
        self._name = name
        self._key = key
        self._attr_translation_key = name
        self._attr_unique_id = f"{coordinator.radiator.address}_{name}"
        self._attr_device_info = radiator_device_info(coordinator)

    @property
    def _value(self) -> bytes | None:
        """Raw value at the last poll."""
        return None if self.coordinator.data is None else self.coordinator.data.settings.get(self._key)

    @property
    def available(self) -> bool:
        return super().available and bool(self._value)

    async def _async_change(self, value: bytes) -> None:
        await self.coordinator.async_change_setting(self._name, self._key, value)
