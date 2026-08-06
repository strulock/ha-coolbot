"""Sensor entities for the CoolBot Pro integration.

This integration is read-only. Set point is exposed as a sensor rather than as a
number or climate entity, so nothing here can change how the cooler runs.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    EntityCategory,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .coordinator import CoolbotCoordinator, device_is_fresh
from .pycoolbot import CoolbotDevice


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
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create one set of sensors per real CoolBot on the account."""
    coordinator: CoolbotCoordinator = hass.data[DOMAIN][entry.entry_id]

    async_add_entities(
        CoolbotSensor(coordinator, device.unique_id, description)
        for device in coordinator.data.values()
        # Empty device slots are skipped entirely. The cloud serves stale pin
        # values for unused slots, so creating entities for them would publish a
        # believable temperature for hardware that does not exist.
        if device.is_provisioned
        for description in SENSORS
    )


class CoolbotSensor(CoordinatorEntity[CoolbotCoordinator], SensorEntity):
    """One reading from one CoolBot."""

    _attr_has_entity_name = True

    entity_description: CoolbotSensorDescription

    def __init__(
        self,
        coordinator: CoolbotCoordinator,
        device_id: str,
        description: CoolbotSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._device_id = device_id
        self._attr_unique_id = f"{device_id}_{description.key}"

        device = self._device
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            manufacturer=MANUFACTURER,
            name=device.name,
            model=f"CoolBot Pro {device.coolbot_hardware}"
            if device.coolbot_hardware
            else "CoolBot Pro",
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

    @property
    def available(self) -> bool:
        device = self._device
        if not self.coordinator.last_update_success or device is None:
            return False
        # A set point is configuration: it remains meaningful while the cooler is
        # offline, whereas a temperature that has stopped updating is misleading.
        if self.entity_description.is_setting:
            return device.is_provisioned
        return device_is_fresh(device)

    @property
    def native_value(self) -> float | str | None:
        device = self._device
        if device is None:
            return None
        return self.entity_description.value_fn(device)

    @callback
    def _handle_coordinator_update(self) -> None:
        # Keep the device registry in step if the CoolBot is renamed in the app.
        super()._handle_coordinator_update()
