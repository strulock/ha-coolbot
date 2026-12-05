"""Shared base for CoolBot Pro entities."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from homeassistant.core import callback
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from pycoolbot import CoolbotDevice

from .const import DOMAIN, MANUFACTURER
from .coordinator import CoolbotConfigEntry, CoolbotCoordinator, device_model


class CoolbotEntity(CoordinatorEntity[CoolbotCoordinator]):
    """An entity belonging to one CoolBot."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: CoolbotCoordinator, device: CoolbotDevice, key: str
    ) -> None:
        """Initialize the entity from a device snapshot."""
        super().__init__(coordinator)
        self._device_id = device.unique_id
        self._attr_unique_id = f"{device.unique_id}_{key}"

        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device.unique_id)},
            manufacturer=MANUFACTURER,
            name=device.name,
            model=device_model(device),
            sw_version=device.jumper_firmware,
            hw_version=device.jumper_hardware,
        )
        if device.mac_address:
            # Lets Home Assistant tie this to the same box seen by router or DHCP
            # integrations.
            self._attr_device_info["connections"] = {
                (CONNECTION_NETWORK_MAC, device.mac_address)
            }

    @property
    def _device(self) -> CoolbotDevice | None:
        return self.coordinator.data.get(self._device_id)


def async_add_device_entities(
    entry: CoolbotConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    build: Callable[[CoolbotCoordinator, CoolbotDevice], Iterable[Entity]],
) -> None:
    """Add a platform's entities for every real CoolBot, now and later.

    Watches every update, not just setup: a cooler held back until its MAC
    replays, or added to the account later, appears after the platform has
    loaded, and gets its entities without a reload.
    """
    coordinator = entry.runtime_data
    added: set[str] = set()

    @callback
    def _add_new_devices() -> None:
        new = [
            device
            for unique_id, device in coordinator.data.items()
            # Empty device slots are skipped entirely. The cloud serves stale pin
            # values for unused slots, so creating entities for them would publish
            # a believable temperature for hardware that does not exist.
            if device.is_provisioned and unique_id not in added
        ]
        if not new:
            return
        added.update(device.unique_id for device in new)
        async_add_entities(
            entity for device in new for entity in build(coordinator, device)
        )

    _add_new_devices()
    entry.async_on_unload(coordinator.async_add_listener(_add_new_devices))
