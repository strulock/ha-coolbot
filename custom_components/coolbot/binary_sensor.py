"""Binary sensor entities for the CoolBot Pro integration.

Read-only like the rest of the integration: these interpret what the CoolBot
reports, and nothing here can change how the cooler runs.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.components.binary_sensor.const import BinarySensorDeviceClass
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from pycoolbot import CoolbotDevice

from .coordinator import CoolbotConfigEntry, CoolbotCoordinator, device_is_fresh
from .entity import CoolbotEntity, async_add_device_entities

# Everything is served from the coordinator's already-received state, so there is
# no I/O to throttle.
PARALLEL_UPDATES = 0

#: The hardware status string the CoolBot reports while healthy.
HARDWARE_STATUS_OK = "OK"


def hardware_problem(device: CoolbotDevice) -> bool | None:
    """Whether the CoolBot reports anything other than a healthy status."""
    status = device.hardware_status
    if status is None:
        return None
    return status.strip().upper() != HARDWARE_STATUS_OK


def temperature_alert(device: CoolbotDevice) -> bool | None:
    """Whether the room is outside the alert thresholds set in the CoolBot app.

    Either threshold may be missing until it replays; the other still applies.
    Unknown only when there is no room reading or no threshold at all.
    """
    room = device.room_temp_f
    high = device.notify_high_f
    low = device.notify_low_f
    if room is None or (high is None and low is None):
        return None
    return (high is not None and room > high) or (low is not None and room < low)


@dataclass(frozen=True, kw_only=True)
class CoolbotBinarySensorDescription(BinarySensorEntityDescription):
    """Describes one CoolBot binary sensor."""

    value_fn: Callable[[CoolbotCoordinator, CoolbotDevice], bool | None]
    #: False for sensors that describe freshness itself, which must stay
    #: available precisely when the readings stop.
    requires_fresh: bool = True


BINARY_SENSORS: tuple[CoolbotBinarySensorDescription, ...] = (
    CoolbotBinarySensorDescription(
        key="connected",
        translation_key="connected",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        # Connected means the cooler is pushing live readings, not that the
        # account profile says ONLINE: that flag is a snapshot taken at login.
        value_fn=lambda coordinator, device: coordinator.is_reporting(device),
        requires_fresh=False,
    ),
    CoolbotBinarySensorDescription(
        key="hardware_problem",
        translation_key="hardware_problem",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda _, device: hardware_problem(device),
    ),
    CoolbotBinarySensorDescription(
        key="temperature_alert",
        translation_key="temperature_alert",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value_fn=lambda _, device: temperature_alert(device),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CoolbotConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create one set of binary sensors per real CoolBot on the account."""
    async_add_device_entities(
        entry,
        async_add_entities,
        lambda coordinator, device: (
            CoolbotBinarySensor(coordinator, device, description)
            for description in BINARY_SENSORS
        ),
    )


class CoolbotBinarySensor(CoolbotEntity, BinarySensorEntity):
    """One on/off condition of one CoolBot."""

    entity_description: CoolbotBinarySensorDescription

    def __init__(
        self,
        coordinator: CoolbotCoordinator,
        device: CoolbotDevice,
        description: CoolbotBinarySensorDescription,
    ) -> None:
        """Initialize the binary sensor from a device snapshot."""
        super().__init__(coordinator, device, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        """Whether the condition can be judged right now."""
        device = self._device
        if not self.coordinator.last_update_success or device is None:
            return False
        if not self.entity_description.requires_fresh:
            return device.is_provisioned
        # A stale reading cannot vouch for an alert either way.
        return device_is_fresh(device)

    @property
    def is_on(self) -> bool | None:
        """Return whether the condition holds."""
        device = self._device
        if device is None:
            return None
        return self.entity_description.value_fn(self.coordinator, device)
