"""Bounded producer and consumer helpers for the isolated Kafka lab."""

from dataclasses import dataclass
import json
import re
from time import monotonic

from kafka_lab import validate_topic
from rating_events import Record, decode, encode, event_key


class DeliveryFailure(RuntimeError):
    def __init__(self, queued, delivered, failures, pending):
        self.queued, self.delivered = queued, delivered
        self.failures, self.pending = failures, pending
        super().__init__(f"Queued {queued}, acknowledged {len(delivered)}, failed {failures}, pending {pending}")


class InvalidMessage(ValueError):
    def __init__(self, category: str, partition: int, offset: int):
        self.category, self.partition, self.offset = category, partition, offset
        super().__init__(f"{category} at partition {partition} offset {offset}")


class PollTimeout(TimeoutError):
    pass


@dataclass(frozen=True)
class Delivery:
    event_id: str
    topic: str
    partition: int
    offset: int


def validate_broker(broker: str) -> None:
    match = re.fullmatch(r"127\.0\.0\.1:([1-9][0-9]{0,4})", broker)
    if match is None or int(match[1]) > 65535:
        raise ValueError("Use an explicit IPv4 loopback broker and port")


def producer_config(broker: str, message_timeout_ms: int) -> dict:
    validate_broker(broker)
    if type(message_timeout_ms) is not int or not 500 <= message_timeout_ms <= 10000:
        raise ValueError("Message timeout must be 500 through 10000 ms")
    return {
        "bootstrap.servers": broker, "acks": "all", "partitioner": "murmur2_random",
        "max.in.flight.requests.per.connection": 1, "message.timeout.ms": message_timeout_ms,
        "request.timeout.ms": 2000, "socket.timeout.ms": 3000, "linger.ms": 0,
    }


def consumer_config(broker: str, group: str) -> dict:
    validate_broker(broker)
    if not re.fullmatch(r"movieverse-lab-[A-Za-z0-9_-]{1,64}", group):
        raise ValueError("Use a dedicated MovieVerse lab group ID")
    return {
        "bootstrap.servers": broker, "group.id": group, "auto.offset.reset": "earliest",
        "enable.auto.commit": False, "enable.auto.offset.store": False,
        "socket.timeout.ms": 3000, "session.timeout.ms": 6000, "heartbeat.interval.ms": 1000,
    }


def publish_events(broker: str, topic: str, events: list[dict], *, message_timeout_ms=3000,
                   deadline_seconds=8.0, factory=None) -> list[Delivery]:
    validate_topic(topic)
    config = producer_config(broker, message_timeout_ms)
    if not 0 < deadline_seconds <= 20:
        raise ValueError("Publish deadline must be positive and at most 20 seconds")
    # Validate the whole batch before opening a client or queuing any message.
    rows = []
    for event in events:
        payload = encode(event)
        rows.append((event["event_id"], event_key(event), payload))
    if len({event_id for event_id, _, _ in rows}) != len(rows):
        raise ValueError("Duplicate event ID in producer batch")
    if factory is None:
        from confluent_kafka import Producer
        factory = Producer
    return publish_bytes(factory(config), topic, rows, deadline_seconds)


def publish_bytes(producer, topic: str, rows: list[tuple[str, bytes, bytes]],
                  deadline_seconds: float) -> list[Delivery]:
    """The raw path also supports deliberately malformed fixtures in the runtime lab."""
    deliveries = {}
    failures = {}
    queued = 0
    deadline = monotonic() + deadline_seconds

    def receipt(event_id, key):
        def delivered(error, message):
            if error is not None:
                failures[event_id] = error.name()
            elif (message.topic() != topic or message.key() != key
                    or message.partition() < 0 or message.offset() < 0):
                failures[event_id] = "INVALID_DELIVERY_METADATA"
            else:
                deliveries[event_id] = Delivery(event_id, topic, message.partition(), message.offset())
        return delivered

    try:
        for event_id, key, value in rows:
            while True:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise DeliveryFailure(queued, deliveries, failures, queued - len(deliveries) - len(failures))
                try:
                    producer.produce(topic, key=key, value=value, on_delivery=receipt(event_id, key))
                except BufferError:
                    producer.poll(min(0.1, remaining))
                    continue
                queued += 1
                producer.poll(0)
                break
        remaining = producer.flush(max(0, deadline - monotonic()))
        unresolved = len(rows) - len(deliveries) - len(failures)
        if remaining or failures or unresolved:
            raise DeliveryFailure(queued, deliveries, failures, max(remaining, unresolved))
        return [deliveries[event_id] for event_id, _, _ in rows]
    finally:
        try:
            if queued > len(deliveries) + len(failures):
                producer.purge(in_queue=True, in_flight=True, blocking=False)
                producer.poll(0)
        finally:
            producer.close()


def decode_message(message, topic: str) -> Record:
    if message.error() is not None:
        raise RuntimeError(f"Consumer polling error: {message.error().name()}")
    partition, offset = message.partition(), message.offset()
    if message.topic() != topic or partition < 0 or offset < 0:
        raise InvalidMessage("invalid_metadata", partition, offset)
    key, payload = message.key(), message.value()
    if not isinstance(payload, bytes):
        raise InvalidMessage("invalid_json", partition, offset)
    try:
        payload.decode("utf-8")
        event = decode(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise InvalidMessage("invalid_json", partition, offset) from error
    except ValueError as error:
        category = "unsupported_schema" if str(error) == "Unsupported schema version" else "invalid_contract"
        raise InvalidMessage(category, partition, offset) from error
    if key != event_key(event):
        raise InvalidMessage("invalid_key", partition, offset)
    return Record(partition, offset, key, payload)


class RatingConsumer:
    def __init__(self, broker: str, topic: str, group: str, *, factory=None):
        validate_topic(topic)
        config = consumer_config(broker, group)
        if factory is None:
            from confluent_kafka import Consumer
            factory = Consumer
        self.client = factory(config)
        self.topic = topic

    def __enter__(self):
        try:
            self.client.subscribe([self.topic])
        except Exception:
            self.client.close()
            raise
        return self

    def __exit__(self, exception_type, exception, traceback):
        self.client.close()

    def poll_validated(self, timeout_seconds: float) -> Record:
        if not 0 < timeout_seconds <= 20:
            raise ValueError("Poll deadline must be positive and at most 20 seconds")
        deadline = monotonic() + timeout_seconds
        while (remaining := deadline - monotonic()) > 0:
            message = self.client.poll(min(0.25, remaining))
            if message is not None:
                return decode_message(message, self.topic)
        raise PollTimeout("Consumer poll deadline elapsed")
