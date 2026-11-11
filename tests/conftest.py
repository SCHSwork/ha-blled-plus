"""Test setup: load the custom integration, run a fake controller."""

import pytest

from .fake_controller import FakeController


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture
async def controller(socket_enabled):
    c = FakeController()
    host = await c.start()
    c.hostport = host
    yield c
    await c.stop()


@pytest.fixture
async def controller_with_login(socket_enabled):
    c = FakeController(login=("lincoln", "secret"))
    c.hostport = await c.start()
    yield c
    await c.stop()


@pytest.fixture
async def lite_controller(socket_enabled):
    c = FakeController(edition="lite")
    c.hostport = await c.start()
    yield c
    await c.stop()
