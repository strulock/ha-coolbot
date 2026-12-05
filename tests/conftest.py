"""Shared fixtures for the CoolBot Pro test suite."""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from pycoolbot import CoolbotDevice
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.coolbot.const import DOMAIN

TEST_EMAIL = "user@example.com"
TEST_PASSWORD = "hunter2"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Allow the custom integration to be loaded by every test."""


def make_device(
    unique_id: str = "coolbot_aabbccddeeff", **overrides: Any
) -> CoolbotDevice:
    """A realistic provisioned CoolBot, overridable per test."""
    fields: dict[str, Any] = {
        "dash_id": 10,
        "device_id": 0,
        "target": "10",
        "name": "Walk-in cooler",
        "unique_id": unique_id,
        "status": "ONLINE",
        "mac_address": "AA:BB:CC:DD:EE:FF",
        "is_provisioned": True,
        "available": True,
        "hardware_status": "Cooling",
        "set_point_f": 40.0,
        "room_temp_f": 38.5,
        "fins_temp_f": 30.2,
        "wifi_dbm": -55.0,
        "coolbot_hardware": "6",
        "jumper_firmware": "1.2.3",
        "last_data_at": datetime.now(UTC),
    }
    fields.update(overrides)
    return CoolbotDevice(**fields)


@pytest.fixture
def mock_client() -> Generator[AsyncMock]:
    """A CoolbotClient double, patched into both call sites."""
    client = AsyncMock()
    client.connected = True
    client.async_get_devices.return_value = [make_device()]
    with (
        patch(
            "custom_components.coolbot.config_flow.CoolbotClient",
            return_value=client,
        ),
        patch(
            "custom_components.coolbot.coordinator.CoolbotClient",
            return_value=client,
        ),
    ):
        yield client


@pytest.fixture
def config_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title=TEST_EMAIL,
        data={"email": TEST_EMAIL, "password": TEST_PASSWORD},
        unique_id=TEST_EMAIL,
    )
