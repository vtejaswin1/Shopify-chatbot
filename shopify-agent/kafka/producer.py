"""
Singleton async Kafka producer.

Usage:
    from kafka.producer import get_producer
    producer = await get_producer()
    await producer.send(CUSTOMER_MESSAGES, payload_dict)
"""

import json
import logging
import os

from aiokafka import AIOKafkaProducer
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")

_producer: AIOKafkaProducer | None = None


async def get_producer() -> AIOKafkaProducer:
    global _producer
    if _producer is None:
        _producer = AIOKafkaProducer(
            bootstrap_servers=KAFKA_BOOTSTRAP,
            value_serializer=lambda v: json.dumps(v).encode("utf-8"),
            acks="all",
            enable_idempotence=True,
        )
        await _producer.start()
        logger.info("[Kafka] Producer connected to %s", KAFKA_BOOTSTRAP)
    return _producer


async def stop_producer() -> None:
    global _producer
    if _producer:
        await _producer.stop()
        _producer = None
        logger.info("[Kafka] Producer stopped.")


async def send_message(topic: str, payload: dict) -> None:
    """Fire-and-forget send with error logging."""
    try:
        producer = await get_producer()
        await producer.send_and_wait(topic, payload)
        logger.debug("[Kafka] Sent to %s: %s", topic, payload)
    except Exception as exc:
        logger.error("[Kafka] Failed to send to %s: %s", topic, exc)
