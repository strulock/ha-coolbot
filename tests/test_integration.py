"""Structural checks for the CoolBot Pro integration.

These import the real modules against a real Home Assistant install, which is
what catches the common failure modes for a custom component: a constant that
moved, a helper renamed, a translation key with no matching string, a manifest
that HACS or HA will reject. They do not spin up a HomeAssistant instance.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
COMPONENT = REPO / "custom_components" / "coolbot"
sys.path.insert(0, str(REPO))


class TestManifest(unittest.TestCase):
    def setUp(self) -> None:
        self.manifest = json.loads(
            (COMPONENT / "manifest.json").read_text(encoding="utf-8")
        )

    def test_required_keys_present(self) -> None:
        for key in (
            "domain",
            "name",
            "codeowners",
            "documentation",
            "iot_class",
            "version",
        ):
            self.assertIn(key, self.manifest)

    def test_domain_matches_folder(self) -> None:
        self.assertEqual(self.manifest["domain"], COMPONENT.name)

    def test_declares_push_not_polling(self) -> None:
        """The cloud pushes to us; a polling class would misdescribe the design."""
        self.assertEqual(self.manifest["iot_class"], "cloud_push")

    def test_config_flow_enabled(self) -> None:
        self.assertTrue(self.manifest["config_flow"])

    def test_protocol_library_is_pinned(self) -> None:
        """The protocol library lives on PyPI and must be pinned to an exact version."""
        (requirement,) = self.manifest["requirements"]
        self.assertRegex(requirement, r"^pycoolbot==\d+\.\d+\.\d+$")


class TestTranslations(unittest.TestCase):
    def setUp(self) -> None:
        # Custom integrations ship finished translations; there is no strings.json.
        self.strings = json.loads(
            (COMPONENT / "translations" / "en.json").read_text(encoding="utf-8")
        )

    def test_no_strings_json(self) -> None:
        self.assertFalse((COMPONENT / "strings.json").exists())

    def test_every_sensor_has_a_name(self) -> None:
        from custom_components.coolbot.sensor import SENSORS

        named = self.strings["entity"]["sensor"]
        for description in SENSORS:
            with self.subTest(sensor=description.key):
                self.assertIn(description.translation_key, named)
                self.assertIn("name", named[description.translation_key])

    def test_the_last_reading_sensor_has_a_name(self) -> None:
        from custom_components.coolbot.sensor import LAST_READING

        self.assertIn("name", self.strings["entity"]["sensor"][LAST_READING.key])

    def test_every_binary_sensor_has_a_name(self) -> None:
        from custom_components.coolbot.binary_sensor import BINARY_SENSORS

        named = self.strings["entity"]["binary_sensor"]
        for description in BINARY_SENSORS:
            with self.subTest(binary_sensor=description.key):
                self.assertIn(description.translation_key, named)
                self.assertIn("name", named[description.translation_key])

    def test_every_config_error_is_reachable(self) -> None:
        """Each declared error string should be one the flow can actually return."""
        from custom_components.coolbot import config_flow

        source = (Path(config_flow.__file__)).read_text(encoding="utf-8")
        for key in self.strings["config"]["error"]:
            with self.subTest(error=key):
                self.assertIn(f'"{key}"', source)


class TestSensors(unittest.TestCase):
    def test_the_four_requested_sensors_exist(self) -> None:
        from custom_components.coolbot.sensor import SENSORS

        keys = {d.key for d in SENSORS}
        for expected in (
            "room_temperature",
            "fin_temperature",
            "set_point",
            "wifi_signal",
        ):
            self.assertIn(expected, keys)

    def test_unique_keys(self) -> None:
        from custom_components.coolbot.sensor import SENSORS

        keys = [d.key for d in SENSORS]
        self.assertEqual(len(set(keys)), len(keys))

    def test_temperatures_are_native_fahrenheit(self) -> None:
        """The wire is always Fahrenheit; HA converts for display."""
        from homeassistant.const import UnitOfTemperature

        from custom_components.coolbot.sensor import SENSORS

        for description in SENSORS:
            if description.key.endswith(("temperature", "set_point")):
                with self.subTest(sensor=description.key):
                    self.assertEqual(
                        description.native_unit_of_measurement,
                        UnitOfTemperature.FAHRENHEIT,
                    )

    def test_signal_is_dbm_and_diagnostic(self) -> None:
        from homeassistant.const import (
            SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
            EntityCategory,
        )

        from custom_components.coolbot.sensor import SENSORS

        signal = next(d for d in SENSORS if d.key == "wifi_signal")
        self.assertEqual(
            signal.native_unit_of_measurement, SIGNAL_STRENGTH_DECIBELS_MILLIWATT
        )
        self.assertEqual(signal.entity_category, EntityCategory.DIAGNOSTIC)

    def test_set_point_is_a_setting_so_it_survives_staleness(self) -> None:
        from custom_components.coolbot.sensor import SENSORS

        set_point = next(d for d in SENSORS if d.key == "set_point")
        self.assertTrue(set_point.is_setting)
        # A measurement must not be marked as a setting, or it would stay
        # "available" while quietly frozen.
        for key in ("room_temperature", "fin_temperature"):
            with self.subTest(sensor=key):
                self.assertFalse(next(d for d in SENSORS if d.key == key).is_setting)

    def test_value_functions_tolerate_missing_readings(self) -> None:
        from pycoolbot import CoolbotDevice

        from custom_components.coolbot.sensor import SENSORS

        empty = CoolbotDevice(
            dash_id=1, device_id=0, target="1", name="x", unique_id="x"
        )
        for description in SENSORS:
            with self.subTest(sensor=description.key):
                self.assertIsNone(description.value_fn(empty))


class TestReadOnly(unittest.TestCase):
    def test_only_read_only_platforms_are_loaded(self) -> None:
        """Sensors and binary sensors have no way to send anything back."""
        from homeassistant.const import Platform

        from custom_components.coolbot import PLATFORMS

        self.assertEqual(set(PLATFORMS), {Platform.BINARY_SENSOR, Platform.SENSOR})

    def test_no_write_entry_points_anywhere(self) -> None:
        """A read-only integration must expose no way to change the cooler."""
        forbidden = (
            "async_set_native_value",
            "async_set_temperature",
            "async_turn_on",
            "async_turn_off",
            "set_pin",
            "async_write",
        )
        for path in COMPONENT.rglob("*.py"):
            source = path.read_text(encoding="utf-8")
            for name in forbidden:
                with self.subTest(file=path.name, method=name):
                    self.assertNotIn(f"def {name}", source)

    def test_the_library_only_ever_sends_read_only_commands(self) -> None:
        """A pin write would be an outbound HARDWARE frame; there must be none.

        Checks the actual send call sites rather than mentions of the constant,
        which legitimately appears where inbound frames are decoded.
        """
        import re

        from pycoolbot import client

        source = Path(client.__file__).read_text(encoding="utf-8")
        sent = set(re.findall(r"await self\._(?:send|request)\(\s*(CMD_\w+)", source))

        allowed = {"CMD_LOGIN", "CMD_LOAD_PROFILE_GZIPPED", "CMD_APP_SYNC", "CMD_PING"}
        self.assertTrue(sent, "no send call sites found; the check would be vacuous")
        self.assertEqual(
            sent - allowed, set(), f"unexpected outbound command(s): {sent - allowed}"
        )
        self.assertNotIn("CMD_HARDWARE", sent)


class TestFreshness(unittest.TestCase):
    def _device(self, **kwargs):
        from pycoolbot import CoolbotDevice

        base = {
            "dash_id": 1,
            "device_id": 0,
            "target": "1",
            "name": "CoolBot",
            "unique_id": "coolbot_abc",
            "is_provisioned": True,
            "available": True,
        }
        return CoolbotDevice(**{**base, **kwargs})

    def test_a_recent_push_is_fresh(self) -> None:
        from datetime import UTC, datetime, timedelta

        from custom_components.coolbot.coordinator import device_is_fresh

        device = self._device(last_data_at=datetime.now(UTC) - timedelta(seconds=5))
        self.assertTrue(device_is_fresh(device))

    def test_a_long_silence_is_not_fresh(self) -> None:
        from datetime import UTC, datetime, timedelta

        from custom_components.coolbot.coordinator import device_is_fresh

        device = self._device(last_data_at=datetime.now(UTC) - timedelta(minutes=10))
        self.assertFalse(device_is_fresh(device))

    def test_an_unprovisioned_slot_is_never_fresh(self) -> None:
        from datetime import UTC, datetime

        from custom_components.coolbot.coordinator import device_is_fresh

        device = self._device(is_provisioned=False, last_data_at=datetime.now(UTC))
        self.assertFalse(device_is_fresh(device))

    def test_nothing_is_fresh_before_a_live_push(self) -> None:
        """The snapshot replayed on connect can be minutes old.

        The account's own status flag is no better: it is a snapshot taken at
        login, so it cannot vouch for readings either.
        """
        from custom_components.coolbot.coordinator import device_is_fresh

        self.assertFalse(device_is_fresh(self._device(available=True)))
        self.assertFalse(device_is_fresh(self._device(available=False)))


class TestImports(unittest.TestCase):
    def test_every_module_imports(self) -> None:
        import importlib

        for name in (
            "__init__",
            "binary_sensor",
            "config_flow",
            "const",
            "coordinator",
            "diagnostics",
            "entity",
            "sensor",
        ):
            with self.subTest(module=name):
                importlib.import_module(f"custom_components.coolbot.{name}")


if __name__ == "__main__":
    unittest.main()
