"""Sensor entities: values and availability."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import AsyncMock

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.coolbot.const import MAINTENANCE_INTERVAL

from . import push, setup_integration
from .conftest import make_device


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    # Assert wire values as-is rather than through metric conversion.
    hass.config.units = US_CUSTOMARY_SYSTEM
    assert await setup_integration(hass, entry)


async def _tick(hass: HomeAssistant) -> None:
    async_fire_time_changed(
        hass, dt_util.utcnow() + MAINTENANCE_INTERVAL + timedelta(seconds=1)
    )
    await hass.async_block_till_done()


async def test_sensor_values(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """Each description surfaces the right field from the device."""
    await _setup(hass, mock_config_entry)

    assert hass.states.get("sensor.walk_in_cooler_room_temperature").state == "38.5"
    assert hass.states.get("sensor.walk_in_cooler_fin_temperature").state == "30.2"
    assert hass.states.get("sensor.walk_in_cooler_set_point").state == "40.0"
    assert hass.states.get("sensor.walk_in_cooler_hardware_status").state == "OK"
    assert (
        hass.states.get("sensor.walk_in_cooler_high_temperature_alert").state == "45.0"
    )
    assert (
        hass.states.get("sensor.walk_in_cooler_low_temperature_alert").state == "33.0"
    )


async def test_wifi_signal_is_disabled_by_default(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """The diagnostic signal sensor registers but stays disabled."""
    await _setup(hass, mock_config_entry)

    assert hass.states.get("sensor.walk_in_cooler_wi_fi_signal") is None
    entry = entity_registry.async_get_entity_id(
        "sensor", "coolbot", "coolbot_aabbccddeeff_wifi_signal"
    )
    assert entry is not None  # registered, just not enabled


async def test_unprovisioned_slots_create_no_entities(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """Empty device slots must not publish believable-looking temperatures."""
    mock_client.async_get_devices.return_value = [
        make_device(),
        make_device(
            unique_id="coolbot_10_1",
            name="Empty slot",
            is_provisioned=False,
            mac_address=None,
        ),
    ]
    await _setup(hass, mock_config_entry)

    assert hass.states.get("sensor.walk_in_cooler_room_temperature") is not None
    assert hass.states.get("sensor.empty_slot_room_temperature") is None


async def test_replayed_snapshot_is_not_trusted_at_startup(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """Before any live push, every measurement is unavailable.

    The server replays a cached snapshot on connect that can be minutes old,
    so publishing it as current would defeat the whole freshness check. The
    set point is configuration, so a replayed value is still the right one.
    """
    mock_client.async_get_devices.return_value = [make_device(last_data_at=None)]
    await _setup(hass, mock_config_entry)

    assert (
        hass.states.get("sensor.walk_in_cooler_room_temperature").state == "unavailable"
    )
    assert hass.states.get("sensor.walk_in_cooler_set_point").state == "40.0"


async def test_stale_measurements_go_unavailable_but_settings_stay(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """Measurements of a cooler that stopped pushing go unavailable."""
    await _setup(hass, mock_config_entry)
    assert hass.states.get("sensor.walk_in_cooler_room_temperature").state == "38.5"

    mock_client.async_get_devices.return_value = [
        make_device(
            last_data_at=dt_util.utcnow() - timedelta(minutes=10), status="OFFLINE"
        )
    ]
    await _tick(hass)

    # The cloud would keep serving 38.5 forever; reporting it would be a lie.
    assert (
        hass.states.get("sensor.walk_in_cooler_room_temperature").state == "unavailable"
    )
    # Settings are configuration, still true while the box is offline.
    assert hass.states.get("sensor.walk_in_cooler_set_point").state == "40.0"
    assert (
        hass.states.get("sensor.walk_in_cooler_high_temperature_alert").state == "45.0"
    )


async def test_entities_survive_a_device_missing_from_one_refresh(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """A device absent from one refresh goes unavailable, not deleted."""
    await _setup(hass, mock_config_entry)

    mock_client.async_get_devices.return_value = [
        make_device(unique_id="coolbot_other", name="Other")
    ]
    await _tick(hass)

    state = hass.states.get("sensor.walk_in_cooler_room_temperature")
    assert state is not None
    assert state.state == "unavailable"


async def test_a_cooler_added_later_appears_without_a_reload(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_config_entry)
    assert hass.states.get("sensor.cellar_room_temperature") is None

    mock_client.async_get_devices.return_value = [
        make_device(),
        make_device(
            unique_id="coolbot_112233445566",
            name="Cellar",
            mac_address="11:22:33:44:55:66",
        ),
    ]
    await _tick(hass)

    state = hass.states.get("sensor.cellar_room_temperature")
    assert state is not None
    assert state.state == "38.5"


LAST_READING = "sensor.walk_in_cooler_last_reading"


async def _setup_with_last_reading(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    entry: MockConfigEntry,
) -> None:
    """Set up with the last reading sensor enabled; it is off by default."""
    entry.add_to_hass(hass)
    entity_registry.async_get_or_create(
        "sensor",
        "coolbot",
        "coolbot_aabbccddeeff_last_reading",
        suggested_object_id="walk_in_cooler_last_reading",
        config_entry=entry,
    )
    hass.config.units = US_CUSTOMARY_SYSTEM
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_last_reading_is_disabled_by_default(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    await _setup(hass, mock_config_entry)

    assert hass.states.get(LAST_READING) is None
    entity_id = entity_registry.async_get_entity_id(
        "sensor", "coolbot", "coolbot_aabbccddeeff_last_reading"
    )
    assert entity_id is not None
    assert (
        entity_registry.async_get(entity_id).disabled_by
        is er.RegistryEntryDisabler.INTEGRATION
    )


async def test_last_reading_stays_available_when_the_cooler_goes_quiet(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """It is most useful exactly when the readings stop."""
    pushed_at = dt_util.utcnow().replace(microsecond=0)
    mock_client.async_get_devices.return_value = [make_device(last_data_at=pushed_at)]
    await _setup_with_last_reading(hass, entity_registry, mock_config_entry)
    assert hass.states.get(LAST_READING).state == pushed_at.isoformat()

    stale = pushed_at - timedelta(minutes=10)
    mock_client.async_get_devices.return_value = [make_device(last_data_at=stale)]
    await _tick(hass)

    assert (
        hass.states.get("sensor.walk_in_cooler_room_temperature").state == "unavailable"
    )
    assert hass.states.get(LAST_READING).state == stale.isoformat()


async def test_last_reading_survives_a_reconnect(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """A new socket has no timestamps of its own until the cooler pushes."""
    pushed_at = dt_util.utcnow().replace(microsecond=0)
    mock_client.async_get_devices.return_value = [make_device(last_data_at=pushed_at)]
    await _setup_with_last_reading(hass, entity_registry, mock_config_entry)

    mock_client.connected = False
    mock_client.async_get_devices.return_value = [make_device(last_data_at=None)]
    await _tick(hass)
    assert mock_client.async_connect.await_count == 2
    assert hass.states.get(LAST_READING).state == pushed_at.isoformat()

    later = pushed_at + timedelta(seconds=15)
    mock_client.async_get_devices.return_value = [make_device(last_data_at=later)]
    await push(hass, mock_client)
    assert hass.states.get(LAST_READING).state == later.isoformat()


async def test_last_reading_is_unknown_before_the_first_push(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """The snapshot replayed on connect carries no time of its own."""
    mock_client.async_get_devices.return_value = [make_device(last_data_at=None)]
    await _setup_with_last_reading(hass, entity_registry, mock_config_entry)

    assert hass.states.get(LAST_READING).state == "unknown"


async def test_a_removed_cooler_forgets_its_last_reading(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    await _setup_with_last_reading(hass, entity_registry, mock_config_entry)

    mock_client.async_get_devices.return_value = []
    await _tick(hass)

    assert hass.states.get(LAST_READING).state == "unavailable"
    assert (
        mock_config_entry.runtime_data.last_reading_at("coolbot_aabbccddeeff") is None
    )
