"""Sensor entities for the CoolBot Pro integration.

This integration is read-only. Set point is exposed as a sensor rather than as a
number or climate entity, so nothing here can change how the cooler runs.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from pycoolbot import CoolbotDevice

from .coordinator import CoolbotConfigEntry, CoolbotCoordinator, device_is_fresh
from .entity import CoolbotEntity, async_add_device_entities

# Everything is served from the coordinator's already-received state, so there is
# no I/O to throttle.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class CoolbotSensorDescription(SensorEntityDescription):
    """Describes one CoolBot sensor."""

    value_fn: Callable[[CoolbotDevice], float | str | None]
    #: True for values that are settings rather than measurements. These stay
    #: readable even when the device stops reporting, because a set point does not
    #: go stale the way a temperature does.
    is_setting: bool = False


# Temperatures are ALWAYS Fahrenheit on the wire. The app's F/C toggle is a local
# display preference and never changes what is sent, so Fahrenheit is declared as
# the native unit and Home Assistant converts for the user's chosen system.
SENSORS: tuple[CoolbotSensorDescription, ...] = (
    CoolbotSensorDescription(
        key="room_temperature",
        translation_key="room_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.FAHRENHEIT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda device: device.room_temp_f,
    ),
    CoolbotSensorDescription(
        key="fin_temperature",
        translation_key="fin_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.FAHRENHEIT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda device: device.fins_temp_f,
    ),
    CoolbotSensorDescription(
        key="set_point",
        translation_key="set_point",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.FAHRENHEIT,
        suggested_display_precision=0,
        is_setting=True,
        value_fn=lambda device: device.set_point_f,
    ),
    # The alert thresholds configured in the CoolBot app. They are settings, so
    # like the set point they stay readable while the cooler is offline.
    CoolbotSensorDescription(
        key="high_alert",
        translation_key="high_alert",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.FAHRENHEIT,
        suggested_display_precision=0,
        is_setting=True,
        value_fn=lambda device: device.notify_high_f,
    ),
    CoolbotSensorDescription(
        key="low_alert",
        translation_key="low_alert",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.FAHRENHEIT,
        suggested_display_precision=0,
        is_setting=True,
        value_fn=lambda device: device.notify_low_f,
    ),
    CoolbotSensorDescription(
        key="wifi_signal",
        translation_key="wifi_signal",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda device: device.wifi_dbm,
    ),
    CoolbotSensorDescription(
        key="hardware_status",
        translation_key="hardware_status",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda device: device.hardware_status,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CoolbotConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create one set of sensors per real CoolBot on the account."""
    async_add_device_entities(
        entry,
        async_add_entities,
        lambda coordinator, device: (
            *(CoolbotSensor(coordinator, device, d) for d in SENSORS),
            CoolbotLastReadingSensor(coordinator, device),
        ),
    )


class CoolbotSensor(CoolbotEntity, SensorEntity):
    """One reading from one CoolBot."""

    entity_description: CoolbotSensorDescription

    def __init__(
        self,
        coordinator: CoolbotCoordinator,
        device: CoolbotDevice,
        description: CoolbotSensorDescription,
    ) -> None:
        """Initialize the sensor from a device snapshot."""
        super().__init__(coordinator, device, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        """Whether the reading can be trusted right now."""
        device = self._device
        if not self.coordinator.last_update_success or device is None:
            return False
        # A setting is configuration: it remains meaningful while the cooler is
        # offline, whereas a temperature that has stopped updating is misleading.
        if self.entity_description.is_setting:
            return device.is_provisioned
        return device_is_fresh(device)

    @property
    def native_value(self) -> float | str | None:
        """Return the current reading."""
        device = self._device
        if device is None:
            return None
        return self.entity_description.value_fn(device)


LAST_READING = SensorEntityDescription(
    key="last_reading",
    translation_key="last_reading",
    device_class=SensorDeviceClass.TIMESTAMP,
    entity_category=EntityCategory.DIAGNOSTIC,
    entity_registry_enabled_default=False,
)


class CoolbotLastReadingSensor(CoolbotEntity, SensorEntity):
    """When a CoolBot last pushed a live reading.

    Most useful exactly when the readings stop, so unlike them it stays
    available while the cooler is silent.
    """

    entity_description = LAST_READING

    def __init__(self, coordinator: CoolbotCoordinator, device: CoolbotDevice) -> None:
        """Initialize the sensor from a device snapshot."""
        super().__init__(coordinator, device, LAST_READING.key)

    @property
    def available(self) -> bool:
        """Whether the cooler is still on the account and the service reachable."""
        device = self._device
        return (
            self.coordinator.last_update_success
            and device is not None
            and device.is_provisioned
        )

    @property
    def native_value(self) -> datetime | None:
        """Return when the last live reading arrived."""
        return self.coordinator.last_reading_at(self._device_id)
