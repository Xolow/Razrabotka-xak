import json

import aio_pika

EXCHANGE = "studentclub.events"
DEAD_EXCHANGE = "studentclub.dead"
ANALYTICS_QUEUE = "studentclub.analytics"
DEAD_QUEUE = "studentclub.analytics.dead"


async def declare_events(channel):
    events = await channel.declare_exchange(EXCHANGE, aio_pika.ExchangeType.TOPIC, durable=True)
    dead = await channel.declare_exchange(DEAD_EXCHANGE, aio_pika.ExchangeType.DIRECT, durable=True)
    dead_queue = await channel.declare_queue(DEAD_QUEUE, durable=True)
    await dead_queue.bind(dead, DEAD_QUEUE)
    queue = await channel.declare_queue(
        ANALYTICS_QUEUE,
        durable=True,
        arguments={
            "x-dead-letter-exchange": DEAD_EXCHANGE,
            "x-dead-letter-routing-key": DEAD_QUEUE,
        },
    )
    for topic in ("student.*", "event.*", "registration.*"):
        await queue.bind(events, topic)
    return events, queue


async def publish_event(exchange, envelope: dict):
    return await exchange.publish(
        aio_pika.Message(
            json.dumps(envelope, ensure_ascii=False).encode(),
            content_type="application/json",
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            message_id=envelope["id"],
        ),
        routing_key=envelope["type"],
        mandatory=False,
        timeout=5,
    )
