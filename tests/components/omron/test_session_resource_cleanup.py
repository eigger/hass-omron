"""Regression tests for BLE resources during cancellation and teardown."""

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from custom_components.omron.omron_ble import connection as connection_module
from custom_components.omron.omron_ble import session as session_module
from custom_components.omron.omron_ble.devices import get_device_config
from custom_components.omron.omron_ble.session import OmronDeviceSession


class _Client:
    def __init__(self):
        self.is_connected = True
        self.disconnected = False

    async def disconnect(self):
        self.disconnected = True
        self.is_connected = False


def test_cancel_during_post_connect_refresh_disconnects_client(monkeypatch):
    client = _Client()
    monkeypatch.setattr(connection_module, "_POST_CONNECT_BOND_SETTLE_SEC", 0)
    monkeypatch.setattr(connection_module, "_SETTLE_POLL_STEP_SEC", 0)

    async def establish(*args, **kwargs):
        return client

    async def cancelled_refresh(_client):
        raise asyncio.CancelledError

    monkeypatch.setattr(connection_module, "establish_connection", establish)
    monkeypatch.setattr(connection_module, "_bleak_refresh_services", cancelled_refresh)

    async def run():
        with pytest.raises(asyncio.CancelledError):
            await connection_module.establish_connection_with_bond_settle(
                SimpleNamespace(details={}), "test"
            )

    asyncio.run(run())
    assert client.disconnected


def test_cancel_cleanup_bounds_disconnect(monkeypatch):
    client = _Client()

    async def hanging_disconnect():
        await asyncio.sleep(3600)

    client.disconnect = hanging_disconnect
    monkeypatch.setattr(connection_module, "DISCONNECT_TIMEOUT_S", 0.02)
    monkeypatch.setattr(connection_module, "_POST_CONNECT_BOND_SETTLE_SEC", 0)
    monkeypatch.setattr(connection_module, "_SETTLE_POLL_STEP_SEC", 0)

    async def establish(*args, **kwargs):
        return client

    async def cancelled_refresh(_client):
        raise asyncio.CancelledError

    monkeypatch.setattr(connection_module, "establish_connection", establish)
    monkeypatch.setattr(connection_module, "_bleak_refresh_services", cancelled_refresh)

    async def run():
        with pytest.raises(asyncio.CancelledError):
            await connection_module.establish_connection_with_bond_settle(
                SimpleNamespace(details={}), "test"
            )

    asyncio.run(asyncio.wait_for(run(), timeout=0.5))


def test_failed_connect_releases_session_pairing_agent(monkeypatch):
    closed = False

    @asynccontextmanager
    async def pairing_agent(*_args):
        yield None

    async def fail_connect(*args, **kwargs):
        raise ConnectionError("connect failed")

    monkeypatch.setattr(session_module, "_bluez_pairing_agent", pairing_agent)

    async def not_paired(_device):
        return False

    monkeypatch.setattr(session_module, "is_local_adapter", lambda _device: True)
    monkeypatch.setattr(session_module, "_bluez_is_paired", not_paired)
    monkeypatch.setattr(
        session_module, "establish_connection_with_bond_settle", fail_connect
    )

    session = OmronDeviceSession(
        SimpleNamespace(address="AA:BB:CC:DD:EE:FF"),
        get_device_config("HEM-7188T1-LEO"),
    )

    # Replace the stack opened by connect with a sentinel whose release is visible.
    class Stack:
        async def enter_async_context(self, context):
            await context.__aenter__()

        async def aclose(self):
            nonlocal closed
            closed = True

    monkeypatch.setattr(session_module, "AsyncExitStack", Stack)

    async def run():
        with pytest.raises(ConnectionError, match="connect failed"):
            await session.connect()

    asyncio.run(run())
    assert closed


def test_aclose_bounds_memory_close(monkeypatch):
    from blesession import subscribe as subscribe_module

    from custom_components.omron.omron_ble import memory_protocol as memory_module

    monkeypatch.setattr(session_module, "DISCONNECT_TIMEOUT_S", 0.02)
    monkeypatch.setattr(memory_module, "DISCONNECT_TIMEOUT_S", 0.02)
    monkeypatch.setattr(subscribe_module, "STOP_NOTIFY_TIMEOUT_S", 0.02)
    client = _Client()

    async def hang(*args, **kwargs):
        await asyncio.sleep(3600)

    client.write_gatt_char = hang
    client.stop_notify = hang
    session = OmronDeviceSession(
        SimpleNamespace(address="AA:BB:CC:DD:EE:FF"), get_device_config("HEM-7155T")
    )
    session._client = client
    session.memory._memory_session_active = True
    asyncio.run(asyncio.wait_for(session.aclose(), timeout=0.5))
    assert session._client is None
    assert client.disconnected


@pytest.mark.parametrize(
    ("paired", "pairing_session", "held"),
    [
        (True, False, False),
        (True, True, True),
        (False, False, True),
        (None, False, True),
    ],
)
def test_session_agent_is_only_held_while_bonding(
    monkeypatch, paired, pairing_session, held
):
    """A bonded cuff re-encrypts with its stored key and never asks the agent."""
    paths = []

    @asynccontextmanager
    async def pairing_agent(path):
        paths.append(path)
        yield None

    async def is_paired(_device):
        return paired

    async def fail_connect(*args, **kwargs):
        raise ConnectionError("connect failed")

    device = SimpleNamespace(
        address="AA:BB:CC:DD:EE:FF",
        details={"path": "/org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF"},
    )
    monkeypatch.setattr(session_module, "_bluez_pairing_agent", pairing_agent)
    monkeypatch.setattr(session_module, "_bluez_is_paired", is_paired)
    monkeypatch.setattr(
        session_module, "establish_connection_with_bond_settle", fail_connect
    )
    session = OmronDeviceSession(
        device, get_device_config("HEM-7188T1-LEO"), pairing_session=pairing_session
    )

    async def run():
        with pytest.raises(ConnectionError):
            await session.connect()

    asyncio.run(run())
    assert paths == (["/org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF"] if held else [])


def test_bond_check_timeout_keeps_the_session_agent(monkeypatch):
    paths = []

    @asynccontextmanager
    async def pairing_agent(path):
        paths.append(path)
        yield None

    async def hang(_device):
        await asyncio.Event().wait()

    async def fail_connect(*args, **kwargs):
        raise ConnectionError("connect failed")

    device = SimpleNamespace(
        address="AA:BB:CC:DD:EE:FF",
        details={"path": "/org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF"},
    )
    monkeypatch.setattr(session_module, "DISCONNECT_TIMEOUT_S", 0.01)
    monkeypatch.setattr(session_module, "_bluez_pairing_agent", pairing_agent)
    monkeypatch.setattr(session_module, "_bluez_is_paired", hang)
    monkeypatch.setattr(
        session_module, "establish_connection_with_bond_settle", fail_connect
    )
    session = OmronDeviceSession(device, get_device_config("HEM-7188T1-LEO"))

    async def run():
        with pytest.raises(ConnectionError):
            await session.connect()

    asyncio.run(run())
    assert paths == ["/org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF"]


def test_aclose_disconnects_owned_client_after_peer_close():
    client = _Client()
    client.is_connected = False
    session = OmronDeviceSession(
        SimpleNamespace(address="AA:BB:CC:DD:EE:FF"),
        get_device_config("HEM-7188T1-LEO"),
    )
    session._client = client

    async def unexpected_wait(*_args):
        pytest.fail("_await_peer_close must not run when already disconnected")

    session._await_peer_close = unexpected_wait
    asyncio.run(session.aclose())
    assert client.disconnected is True
    assert session._client is None


def test_aclose_skips_disconnect_after_handoff():
    client = _Client()
    client.is_connected = False
    session = OmronDeviceSession(
        SimpleNamespace(address="AA:BB:CC:DD:EE:FF"),
        get_device_config("HEM-7188T1-LEO"),
    )
    session._client = client
    session.release_for_handoff()

    asyncio.run(session.aclose())
    assert client.disconnected is False
    assert session._client is None
