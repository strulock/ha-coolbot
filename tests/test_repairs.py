"""Repair issue raised when the CoolBot service is no longer understood."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import AsyncMock

from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
from pycoolbot import CoolbotError, CoolbotProtocolError
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.coolbot.const import (
    DOMAIN,
    MAINTENANCE_INTERVAL,
    protocol_issue_id,
)

from . import setup_integration
from .conftest import TEST_EMAIL, TEST_PASSWORD

ROOM_TEMPERATURE = "sensor.walk_in_cooler_room_temperature"


async def _tick(hass: HomeAssistant) -> None:
    async_fire_time_changed(
        hass, dt_util.utcnow() + MAINTENANCE_INTERVAL + timedelta(seconds=1)
    )
    await hass.async_block_till_done()


def _issue(hass: HomeAssistant, entry: MockConfigEntry) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, protocol_issue_id(entry.entry_id))


async def test_a_protocol_change_at_setup_raises_a_repair_not_reauth(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """The password is not the problem, so the user is not asked for it."""
    mock_client.async_connect.side_effect = CoolbotProtocolError(
        "login not understood: illegal command"
    )

    assert not await setup_integration(hass, mock_config_entry)

    # Still retried, so a change the vendor reverts recovers on its own.
    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    issue = _issue(hass, mock_config_entry)
    assert issue is not None
    assert issue.severity is ir.IssueSeverity.ERROR
    assert not issue.is_fixable
    assert issue.translation_placeholders == {
        "account": TEST_EMAIL,
        "error": "login not understood: illegal command",
    }


async def test_a_protocol_change_mid_flight_raises_a_repair_that_clears(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    assert await setup_integration(hass, mock_config_entry)
    assert _issue(hass, mock_config_entry) is None

    mock_client.connected = False
    mock_client.async_connect.side_effect = CoolbotProtocolError(
        "account profile could not be read"
    )
    await _tick(hass)

    assert _issue(hass, mock_config_entry) is not None
    assert hass.states.get(ROOM_TEMPERATURE).state == "unavailable"

    # Understood again: the next connect clears the repair.
    mock_client.async_connect.side_effect = None
    await _tick(hass)

    assert _issue(hass, mock_config_entry) is None
    assert hass.states.get(ROOM_TEMPERATURE).state != "unavailable"


async def test_an_ordinary_outage_raises_no_repair(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """Waiting fixes a network failure, so there is nothing to repair."""
    assert await setup_integration(hass, mock_config_entry)

    mock_client.connected = False
    mock_client.async_connect.side_effect = CoolbotError("could not connect")
    await _tick(hass)

    assert hass.states.get(ROOM_TEMPERATURE).state == "unavailable"
    assert _issue(hass, mock_config_entry) is None


async def test_the_config_flow_reports_a_protocol_change(
    hass: HomeAssistant, mock_client: AsyncMock
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    mock_client.async_connect.side_effect = CoolbotProtocolError("illegal command")

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"email": TEST_EMAIL, "password": TEST_PASSWORD}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "protocol_error"}


async def test_a_healthy_account_does_not_clear_another_accounts_repair(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """Each account has its own repair; one connecting says nothing of another."""
    mock_client.async_connect.side_effect = CoolbotProtocolError("illegal command")
    assert not await setup_integration(hass, mock_config_entry)
    assert _issue(hass, mock_config_entry) is not None

    other = MockConfigEntry(
        domain=DOMAIN,
        title="other@example.com",
        data={"email": "other@example.com", "password": "pw"},
        unique_id="other@example.com",
    )
    mock_client.async_connect.side_effect = None
    assert await setup_integration(hass, other)

    assert _issue(hass, mock_config_entry) is not None
    assert _issue(hass, other) is None


async def test_deleting_the_entry_clears_its_repair(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    mock_client.async_connect.side_effect = CoolbotProtocolError("illegal command")
    assert not await setup_integration(hass, mock_config_entry)
    assert _issue(hass, mock_config_entry) is not None

    assert await hass.config_entries.async_remove(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert _issue(hass, mock_config_entry) is None
