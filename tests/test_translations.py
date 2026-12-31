"""Tests of the user interface texts in all languages."""

import json
from pathlib import Path
import string

from homeassistant.helpers.translation import async_get_translations
import pytest

from custom_components.smart_floor_heating.const import DOMAIN

FOLDER = Path(__file__).parents[1] / "custom_components" / DOMAIN / "translations"
LANGUAGES = sorted(path.stem for path in FOLDER.glob("*.json") if path.stem != "en")


def flatten(value, path=""):
    """Return all texts by their path."""
    if isinstance(value, str):
        return {path: value}
    result = {}
    for key, child in value.items():
        result |= flatten(child, f"{path}.{key}")
    return result


def load(language):
    """Return the texts of a language."""
    return flatten(json.loads((FOLDER / f"{language}.json").read_text("utf-8")))


def placeholders(text):
    """Return the names of the placeholders in a text."""
    return {field for _, field, _, _ in string.Formatter().parse(text) if field}


def test_expected_languages():
    assert LANGUAGES == ["fi", "sv"]


@pytest.mark.parametrize("language", LANGUAGES)
def test_complete(language):
    english, translated = load("en"), load(language)
    assert translated.keys() == english.keys()
    for key, text in translated.items():
        assert text.strip(), key
        assert placeholders(text) == placeholders(english[key]), key


@pytest.mark.parametrize(
    ("language", "entity_id", "name", "reason"),
    [
        ("sv", "sensor.bathroom_forvantad_temperatur", "Förväntad temperatur", "Värme"),
        ("fi", "sensor.bathroom_ennustettu_lampotila", "Ennustettu lämpötila", "Lämm"),
    ],
)
async def test_used_by_home_assistant(zone, hass, language, entity_id, name, reason):
    hass.config.language = language
    await zone.setup(20.0)
    state = hass.states.get(entity_id)
    assert state.attributes["friendly_name"] == f"Bathroom {name}"
    texts = await async_get_translations(hass, language, "entity", {DOMAIN})
    key = f"component.{DOMAIN}.entity.climate.thermostat.state_attributes"
    assert texts[f"{key}.control_reason.state.{zone.reason}"].startswith(reason)
    issues = await async_get_translations(hass, language, "issues", {DOMAIN})
    title = issues[f"component.{DOMAIN}.issues.insufficient_heat.title"]
    assert title.format(name="Hall").startswith("Hall ")
