"""Validate the shipped YAML examples with the installed Home Assistant runtime.

Run from the repository root in the test virtual environment:
    python examples/scripts/validate_examples.py

This checks schemas and template boundary behavior. It does not operate a device
or claim that dashboard controls were exercised in a browser.
"""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from homeassistant.components.automation.config import (
    AUTOMATION_BLUEPRINT_SCHEMA,
    PLATFORM_SCHEMA,
)
from homeassistant.components.blueprint.models import Blueprint, BlueprintInputs
from homeassistant.components.template.config import CONFIG_SECTION_SCHEMA
from homeassistant.components.utility_meter import CONFIG_SCHEMA as UTILITY_SCHEMA
from homeassistant.core import HomeAssistant
from homeassistant.helpers.template import Template
from homeassistant.util import yaml as yaml_util

ROOT = Path(__file__).resolve().parents[2]


async def validate(hass: HomeAssistant) -> None:
    """Check blueprint substitution and guard behavior without network access."""
    blueprint_path = ROOT / "blueprints/automation/watercryst/problem_or_offline.yaml"
    blueprint = Blueprint(
        yaml_util.load_yaml(str(blueprint_path)),
        expected_domain="automation",
        schema=AUTOMATION_BLUEPRINT_SCHEMA,
    )
    assert blueprint.validate() is None
    inputs = BlueprintInputs(
        blueprint,
        {
            "use_blueprint": {
                "path": "watercryst/problem_or_offline.yaml",
                "input": {
                    "problem_sensor": "binary_sensor.biocat_problem",
                    "online_sensor": "binary_sensor.biocat_connection",
                },
            }
        },
    )
    inputs.validate()
    automation = PLATFORM_SCHEMA(inputs.async_substitute())
    assert len(automation["triggers"]) == 3
    assert automation["actions"][0]["action"] == "persistent_notification.create"
    print("PASS: blueprint metadata, input substitution, and automation schema")

    package = yaml_util.load_yaml(str(ROOT / "examples/watercryst_package.yaml"))
    for section in package["template"]:
        CONFIG_SECTION_SCHEMA(section)
    UTILITY_SCHEMA(package)
    print("PASS: template sensor/binary-sensor and utility-meter schemas")

    sensor = package["template"][0]["sensor"][0]
    availability = Template(sensor["availability"], hass)
    value = Template(sensor["state"], hass)
    for source in ("unknown", "unavailable", "invalid", "-1", "nan", "inf"):
        hass.states.async_set("sensor.biocat_total_water_consumption", source)
        assert availability.async_render() is False, source
    for source, expected in (("0", 0), ("1234.5", 1.2345)):
        hass.states.async_set("sensor.biocat_total_water_consumption", source)
        assert availability.async_render() is True
        assert float(value.async_render()) == expected

    binary = package["template"][0]["binary_sensor"][0]
    binary_available = Template(binary["availability"], hass)
    binary_value = Template(binary["state"], hass)
    for source in ("unknown", "unavailable", "opening", "closing"):
        hass.states.async_set("valve.biocat_water_supply", source)
        assert binary_available.async_render() is False, source
    for source, expected in (("open", True), ("closed", False)):
        hass.states.async_set("valve.biocat_water_supply", source)
        assert binary_available.async_render() is True
        assert binary_value.async_render() is expected
    print("PASS: unknown/unavailable/invalid source guards and unit conversion")

    dashboard = yaml_util.load_yaml(str(ROOT / "examples/dashboard.yaml"))
    assert dashboard["views"] and dashboard["views"][0]["cards"]

    def check_cards(cards: list[dict]) -> None:
        for card in cards:
            assert not card["type"].startswith("custom:"), card["type"]
            action = card.get("tap_action", {})
            if action.get("perform_action") == "valve.open_valve":
                assert action.get("confirmation")
            if children := card.get("cards"):
                check_cards(children)

    check_cards(dashboard["views"][0]["cards"])
    print("PASS: dashboard YAML, native-card restriction, and open-valve confirmation")
    print("Dashboard rendering and physical actions still need manual acceptance.")


async def main() -> None:
    """Use a temporary, local Home Assistant instance for schema validators."""
    with TemporaryDirectory(prefix="watercryst-example-validation-") as temp_dir:
        hass = HomeAssistant(temp_dir)
        try:
            await validate(hass)
        finally:
            await hass.async_stop(force=True)


if __name__ == "__main__":
    asyncio.run(main())
