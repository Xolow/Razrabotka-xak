import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from club import outbox
from club.config import Settings


@pytest.mark.parametrize("disconnect", ["connection", "channel"])
async def test_outbox_reconnects_after_remote_connection_or_channel_closure(
    monkeypatch, disconnect
):
    connected = asyncio.Event()
    connected.set()
    channel = SimpleNamespace(is_closed=False)

    class Connection:
        is_closed = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            pass

        async def channel(self, *, publisher_confirms):
            assert publisher_confirms
            return channel

    connection = Connection()
    connection.connected = connected
    calls = AsyncMock(side_effect=[connection, asyncio.CancelledError()])
    declared = AsyncMock(return_value=("exchange", None))

    async def dispatch(_database, exchange):
        assert connected.is_set() and not channel.is_closed
        assert exchange == "exchange"
        if disconnect == "connection":
            connected.clear()
        else:
            channel.is_closed = True
        return True

    dispatched = AsyncMock(side_effect=dispatch)
    monkeypatch.setattr(outbox.aio_pika, "connect", calls)
    monkeypatch.setattr(outbox, "declare_events", declared)
    monkeypatch.setattr(outbox, "dispatch_next", dispatched)

    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(outbox.run_outbox(Settings(service="event"), None), timeout=2.5)

    assert calls.await_count == 2
    dispatched.assert_awaited_once()
