"""Test of the icon that is shown for the integration."""

from http import HTTPStatus
import struct

from homeassistant.setup import async_setup_component
import pytest

from custom_components.smart_floor_heating.const import DOMAIN


@pytest.mark.parametrize(("name", "size"), [("icon.png", 256), ("icon@2x.png", 512)])
async def test_home_assistant_serves_the_icon(hass, hass_client, name, size):
    pytest.importorskip(
        "homeassistant.components.brands", reason="Too old to show included icons"
    )
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "brands", {})
    client = await hass_client()
    response = await client.get(f"/api/brands/integration/{DOMAIN}/{name}")
    assert response.status == HTTPStatus.OK
    image = await response.read()
    assert image.startswith(b"\x89PNG")
    assert struct.unpack(">II", image[16:24]) == (size, size)
