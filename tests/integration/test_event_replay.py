import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from club import replay
from pamqp.commands import Basic


async def test_reset_only_exhausted_unpublished():
    row = SimpleNamespace(attempts=12, published_at=None, last_attempt_at=datetime.now(UTC))
    session = SimpleNamespace(scalar=AsyncMock(return_value=row))

    @asynccontextmanager
    async def begin():
        yield session

    database = SimpleNamespace(sessions=SimpleNamespace(begin=begin))
    assert await replay.reset_outbox(database, uuid4())
    assert row.attempts == 0 and row.last_attempt_at is None
    assert not await replay.reset_outbox(database, uuid4())
    row.attempts = 12
    row.published_at = datetime.now(UTC)
    assert not await replay.reset_outbox(database, uuid4())


def make_message(valid=True):
    event_id = str(uuid4())
    body = {
        "id": event_id,
        "type": "student.updated",
        "version": 1,
        "created_at": datetime.now(UTC).isoformat(),
        "payload": {
            "id": str(uuid4()),
            "archived": False,
            "updated_at": datetime.now(UTC).isoformat(),
        },
    }
    if not valid:
        body["type"] = "other.updated"
    return SimpleNamespace(
        body=json.dumps(body).encode(), message_id=event_id, ack=AsyncMock(), nack=AsyncMock()
    )


@pytest.fixture
def setup(monkeypatch):
    exchange = SimpleNamespace(publish=AsyncMock(return_value=Basic.Ack(delivery_tag=1)))
    queue = SimpleNamespace(get=AsyncMock())
    channel = SimpleNamespace(get_queue=AsyncMock(return_value=queue))
    monkeypatch.setattr(replay, "declare_events", AsyncMock(return_value=(exchange, None)))
    return exchange, queue, channel


async def test_replay_confirms_before_ack_and_retains_incompatible(setup):
    exchange, queue, channel = setup
    bad, good = make_message(False), make_message()
    queue.get.side_effect = [bad, good, None]
    assert await replay.replay_dead_letters(channel, 3) == (1, 1)
    bad.nack.assert_awaited_once_with(requeue=True)
    bad.ack.assert_not_awaited()
    good.ack.assert_awaited_once()
    call = exchange.publish.await_args
    assert call.kwargs["mandatory"] is True
    assert call.kwargs["routing_key"] == "student.updated"
    assert call.args[0].message_id == good.message_id


@pytest.mark.parametrize("failure", [RuntimeError("unroutable"), Basic.Nack(delivery_tag=1)])
async def test_failed_publish_requeues_without_ack(setup, failure):
    exchange, queue, channel = setup
    message = make_message()
    queue.get.return_value = message
    if isinstance(failure, Exception):
        exchange.publish.side_effect = failure
    else:
        exchange.publish.return_value = failure
    with pytest.raises(RuntimeError):
        await replay.replay_dead_letters(channel, 1)
    message.ack.assert_not_awaited()
    message.nack.assert_awaited_once_with(requeue=True)
