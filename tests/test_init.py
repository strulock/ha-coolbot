"""Setup, unload, and device-removal behavior."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import AsyncMock

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util
from pycoolbot import CoolbotAuthError, CoolbotError
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.coolbot import async_remove_config_entry_device
from custom_components.coolbot.const import DOMAIN, MAINTENANCE_INTERVAL

from . import setup_integration
from .conftest import make_device


async def _tick(hass: HomeAssistant) -> None:
    async_fire_time_changed(
        hass, dt_util.utcnow() + MAINTENANCE_INTERVAL + timedelta(seconds=1)
    )
    await hass.async_block_till_done()


async def test_setup_and_unload(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """The entry loads, exposes runtime data, and closes its socket on unload."""
    assert await setup_integration(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert mock_config_entry.runtime_data is not None

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED
    mock_client.async_close.assert_awaited()


async def test_setup_retries_when_service_is_unreachable(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """A connection failure at setup schedules a retry, not a hard error.

    The failed client is closed rather than leaked: a rejected connect still
    leaves its socket and reader task running until someone closes it.
    """
    mock_client.async_connect.side_effect = CoolbotError("down")

    assert not await setup_integration(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY
    mock_client.async_close.assert_awaited()


async def test_an_aborted_first_refresh_closes_the_socket(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """When setup fails after connecting, nothing else can close the socket.

    An unexpected error is the case that matters: the library's own errors are
    already closed by the refresh itself, but runtime_data is never assigned,
    so an unhandled one would otherwise leave the connection open for good.
    """
    mock_client.get_devices.side_effect = RuntimeError("surprise")

    assert not await setup_integration(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY
    mock_client.async_close.assert_awaited()


async def test_setup_succeeds_for_an_account_with_no_devices(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """An account reporting no coolers loads rather than retrying forever."""
    mock_client.async_get_devices.return_value = []

    assert await setup_integration(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert mock_config_entry.runtime_data.data == {}


async def test_setup_starts_reauth_on_bad_credentials(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """Rejected credentials stop setup and ask the user for a new password.

    Retrying would never succeed with a wrong password, so the entry fails
    setup and a reauth flow opens instead.
    """
    mock_client.async_connect.side_effect = CoolbotAuthError("rejected")

    assert not await setup_integration(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert any(flow["context"]["source"] == "reauth" for flow in flows)


async def test_hardware_details_that_replay_late_reach_the_registry(
    hass: HomeAssistant,
    device_registry: dr.DeviceRegistry,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Model and firmware pins can replay after the cooler is created.

    Connecting waits for the pins that identify a cooler, not for all of them,
    and device info is only read when an entity is added, so these details
    would otherwise stay missing until the entry is reloaded.
    """
    mock_client.async_get_devices.return_value = [
        make_device(coolbot_hardware=None, jumper_firmware=None)
    ]
    assert await setup_integration(hass, mock_config_entry)

    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, "coolbot_aabbccddeeff"), mock_config_entry.entry_id
    )
    assert device is not None
    assert device.model == "CoolBot Pro"
    assert device.sw_version is None

    mock_client.async_get_devices.return_value = [make_device()]
    await _tick(hass)

    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, "coolbot_aabbccddeeff"), mock_config_entry.entry_id
    )
    assert device is not None
    assert device.model == "CoolBot Pro 6"
    assert device.sw_version == "1.2.3"


async def test_a_rename_in_the_account_reaches_the_registry(
    hass: HomeAssistant,
    device_registry: dr.DeviceRegistry,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """A cooler renamed in the CoolBot account is renamed here too.

    Device info is only read when an entity is added, so without the refresh
    writing the name to the registry the old name would stick until the entry
    is reloaded.
    """
    assert await setup_integration(hass, mock_config_entry)

    mock_client.async_get_devices.return_value = [make_device(name="Flower cooler")]
    await _tick(hass)

    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, "coolbot_aabbccddeeff"), mock_config_entry.entry_id
    )
    assert device is not None
    assert device.name == "Flower cooler"


async def test_removing_a_device_the_account_still_reports_is_refused(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """A device still on the account would just be recreated, so keep it."""
    assert await setup_integration(hass, mock_config_entry)

    registry = dr.async_get(hass)
    device = registry.async_get_device_by_identifier(
        (DOMAIN, "coolbot_aabbccddeeff"), mock_config_entry.entry_id
    )
    assert device is not None
    assert not await async_remove_config_entry_device(hass, mock_config_entry, device)


async def test_removing_a_vanished_device_is_allowed(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    assert await setup_integration(hass, mock_config_entry)

    registry = dr.async_get(hass)
    orphan = registry.async_get_or_create(
        config_entry_id=mock_config_entry.entry_id,
        identifiers={(DOMAIN, "coolbot_gone")},
    )
    assert await async_remove_config_entry_device(hass, mock_config_entry, orphan)


async def test_the_last_cooler_removed_from_the_account_can_be_deleted(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """An emptied account must not pin its last device in place.

    An empty device list used to be treated as a failed update, which kept the
    previous devices and made the last one impossible to delete.
    """
    assert await setup_integration(hass, mock_config_entry)
    registry = dr.async_get(hass)
    device = registry.async_get_device_by_identifier(
        (DOMAIN, "coolbot_aabbccddeeff"), mock_config_entry.entry_id
    )
    assert device is not None

    mock_client.async_get_devices.return_value = []
    await _tick(hass)

    assert await async_remove_config_entry_device(hass, mock_config_entry, device)
