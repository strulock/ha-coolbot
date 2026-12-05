"""Binary sensor entities: connectivity, hardware problems, temperature alerts."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pycoolbot import CoolbotError
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.coolbot.binary_sensor import hardware_problem, temperature_alert
from custom_components.coolbot.const import MAINTENANCE_INTERVAL

from . import push, setup_integration
from .conftest import make_device

CONNECTED = "binary_sensor.walk_in_cooler_connected"
HARDWARE_PROBLEM = "binary_sensor.walk_in_cooler_hardware_problem"
TEMPERATURE_ALERT = "binary_sensor.walk_in_cooler_temperature_alert"


async def _tick(hass: HomeAssistant) -> None:
    async_fire_time_changed(
        hass, dt_util.utcnow() + MAINTENANCE_INTERVAL + timedelta(seconds=1)
    )
    await hass.async_block_till_done()


async def test_a_healthy_cooler(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    assert await setup_integration(hass, mock_config_entry)

    assert hass.states.get(CONNECTED).state == "on"
    assert hass.states.get(HARDWARE_PROBLEM).state == "off"
    assert hass.states.get(TEMPERATURE_ALERT).state == "off"


async def test_a_cooler_that_stops_reporting_shows_as_disconnected(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """Connected stays available exactly when the readings go stale.

    The alerts go unavailable instead: a frozen reading cannot vouch for
    whether the room is in range.
    """
    assert await setup_integration(hass, mock_config_entry)

    mock_client.async_get_devices.return_value = [
        make_device(last_data_at=dt_util.utcnow() - timedelta(minutes=10))
    ]
    await _tick(hass)

    assert hass.states.get(CONNECTED).state == "off"
    assert hass.states.get(HARDWARE_PROBLEM).state == "unavailable"
    assert hass.states.get(TEMPERATURE_ALERT).state == "unavailable"

    mock_client.async_get_devices.return_value = [make_device()]
    await push(hass, mock_client)
    assert hass.states.get(CONNECTED).state == "on"
    assert hass.states.get(TEMPERATURE_ALERT).state == "off"


async def test_a_reconnect_does_not_flap_connected(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """A new socket has no live push yet, but the cooler never disconnected.

    A brief off after every reconnect would fill the history with outages
    that never happened, and trip any automation without a long enough for:.
    """
    assert await setup_integration(hass, mock_config_entry)
    assert hass.states.get(CONNECTED).state == "on"

    mock_client.connected = False  # the socket dropped
    mock_client.async_get_devices.return_value = [make_device(last_data_at=None)]
    await _tick(hass)
    assert mock_client.async_connect.await_count == 2  # reconnected
    assert hass.states.get(CONNECTED).state == "on"


async def test_a_cooler_waiting_for_its_first_push_is_not_connected(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """The snapshot replayed on connect does not count as the cooler reporting."""
    mock_client.async_get_devices.return_value = [make_device(last_data_at=None)]
    assert await setup_integration(hass, mock_config_entry)

    assert hass.states.get(CONNECTED).state == "off"


async def test_everything_is_unavailable_when_the_service_is(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """Without the service there is no telling whether the cooler is connected."""
    assert await setup_integration(hass, mock_config_entry)

    mock_client.async_ping.side_effect = CoolbotError("socket lost")
    await _tick(hass)

    for entity_id in (CONNECTED, HARDWARE_PROBLEM, TEMPERATURE_ALERT):
        assert hass.states.get(entity_id).state == "unavailable"


async def test_a_room_outside_the_thresholds_raises_the_alert(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    assert await setup_integration(hass, mock_config_entry)

    mock_client.async_get_devices.return_value = [make_device(room_temp_f=47.3)]
    await push(hass, mock_client)
    assert hass.states.get(TEMPERATURE_ALERT).state == "on"

    mock_client.async_get_devices.return_value = [make_device(room_temp_f=31.0)]
    await push(hass, mock_client)
    assert hass.states.get(TEMPERATURE_ALERT).state == "on"

    mock_client.async_get_devices.return_value = [make_device(room_temp_f=40.0)]
    await push(hass, mock_client)
    assert hass.states.get(TEMPERATURE_ALERT).state == "off"


async def test_a_bad_hardware_status_is_a_problem(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    assert await setup_integration(hass, mock_config_entry)

    mock_client.async_get_devices.return_value = [
        make_device(hardware_status="Sensor fault")
    ]
    await push(hass, mock_client)
    assert hass.states.get(HARDWARE_PROBLEM).state == "on"


async def test_unprovisioned_slots_create_no_binary_sensors(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    mock_client.async_get_devices.return_value = [
        make_device(),
        make_device(
            unique_id="coolbot_empty",
            name="Empty slot",
            is_provisioned=False,
            mac_address=None,
        ),
    ]
    assert await setup_integration(hass, mock_config_entry)

    assert hass.states.get(CONNECTED) is not None
    assert hass.states.get("binary_sensor.empty_slot_connected") is None


@pytest.mark.parametrize(
    ("status", "expected"),
    [("OK", False), (" ok ", False), ("Sensor fault", True), (None, None)],
)
def test_hardware_problem(status: str | None, expected: bool | None) -> None:
    assert hardware_problem(make_device(hardware_status=status)) is expected


@pytest.mark.parametrize(
    ("room", "high", "low", "expected"),
    [
        (40.0, 45.0, 33.0, False),
        (45.0, 45.0, 33.0, False),  # at the threshold is not past it
        (45.1, 45.0, 33.0, True),
        (32.9, 45.0, 33.0, True),
        (50.0, 45.0, None, True),  # one known threshold still applies
        (20.0, None, 33.0, True),
        (40.0, None, None, None),  # nothing to compare against
        (None, 45.0, 33.0, None),  # no reading
    ],
)
def test_temperature_alert(
    room: float | None, high: float | None, low: float | None, expected: bool | None
) -> None:
    device = make_device(room_temp_f=room, notify_high_f=high, notify_low_f=low)
    assert temperature_alert(device) is expected
