from dataclasses import dataclass
from time import sleep
import importlib.util
import json
from unittest.mock import Mock
import unittest

from python_clients import (
    DeliveryFailure, InvalidMessage, PollTimeout, RatingConsumer, consumer_config,
    decode_message, producer_config, publish_events,
)
from rating_events import Record, encode, event_key, fixture, reconcile

BROKER = "127.0.0.1:19092"
TOPIC = "movieverse.ratings.python.v1"
GROUP = "movieverse-lab-unit"


@dataclass
class FakeMessage:
    message_key: bytes
    payload: bytes
    number: int = 0

    def error(self):
        return None

    def key(self):
        return self.message_key

    def value(self):
        return self.payload

    def topic(self):
        return TOPIC

    def partition(self):
        return 1

    def offset(self):
        return self.number


class FakeProducer:
    def __init__(self, error=None, pending=False):
        self.error = error
        self.pending = pending
        self.queued = []
        self.flush_seconds = None
        self.closed = self.purged = False

    def produce(self, topic, *, key, value, on_delivery):
        self.queued.append((FakeMessage(key, value, len(self.queued)), on_delivery))

    def poll(self, timeout):
        if timeout < 0:
            raise AssertionError("negative poll timeout")

    def flush(self, timeout):
        self.flush_seconds = timeout
        if self.pending:
            return len(self.queued)
        for msg, callback in self.queued:
            callback(self.error, msg)
        return 0

    def purge(self, **kwargs):
        self.purged = not kwargs["blocking"]

    def close(self):
        self.closed = True


class ProducerTests(unittest.TestCase):
    def test_loopback_and_bounded_configuration(self):
        self.assertEqual(producer_config(BROKER, 3000)["message.timeout.ms"], 3000)
        for broker in ("example.org:19092", "127.0.0.1:65536", "127.0.0.1:1,127.0.0.1:2"):
            with self.subTest(broker=broker), self.assertRaises(ValueError):
                producer_config(broker, 3000)
        with self.assertRaises(ValueError):
            producer_config(BROKER, 0)

    def test_callback_metadata_and_payload(self):
        events = fixture()[:2]
        producer = FakeProducer()
        receipts = publish_events(BROKER, TOPIC, events, factory=lambda _: producer)
        self.assertEqual([(r.event_id, r.partition, r.offset) for r in receipts],
                         [(event["event_id"], 1, i) for i, event in enumerate(events)])
        self.assertEqual([msg.key() for msg, _ in producer.queued], list(map(event_key, events)))
        self.assertEqual([msg.value() for msg, _ in producer.queued], list(map(encode, events)))
        self.assertTrue(producer.closed)

    def test_invalid_event_does_not_open_producer(self):
        factory = Mock()
        with self.assertRaises(ValueError):
            publish_events(BROKER, TOPIC, [fixture()[0], {**fixture()[1], "rating": 3.25}], factory=factory)
        factory.assert_not_called()

    def test_delivery_failure_reports_actual_callback(self):
        err = Mock()
        err.name.return_value = "_MSG_TIMED_OUT"
        producer = FakeProducer(error=err)
        with self.assertRaises(DeliveryFailure) as caught:
            publish_events(BROKER, TOPIC, fixture()[:1], factory=lambda _: producer)
        self.assertEqual(caught.exception.failures, {"synthetic-01": "_MSG_TIMED_OUT"})
        self.assertEqual((caught.exception.queued, len(caught.exception.delivered)), (1, 0))
        self.assertTrue(producer.closed)

    def test_flush_is_bounded_and_pending_is_not_delivery(self):
        producer = FakeProducer(pending=True)
        with self.assertRaises(DeliveryFailure) as caught:
            publish_events(BROKER, TOPIC, fixture()[:1], deadline_seconds=0.4, factory=lambda _: producer)
        self.assertEqual(caught.exception.pending, 1)
        self.assertGreater(producer.flush_seconds, 0)
        self.assertLessEqual(producer.flush_seconds, 0.4)
        self.assertTrue(producer.purged and producer.closed)


class ConsumerTests(unittest.TestCase):
    def test_explicit_configuration_and_metadata(self):
        event = fixture()[0]
        msg = FakeMessage(event_key(event), encode(event))
        client = Mock()
        client.poll.return_value = msg
        factory = Mock(return_value=client)
        with RatingConsumer(BROKER, TOPIC, GROUP, factory=factory) as consumer:
            self.assertEqual(consumer.poll_validated(0.5), Record(1, 0, msg.key(), msg.value()))
        self.assertEqual(factory.call_args.args[0], consumer_config(BROKER, GROUP))
        self.assertFalse(factory.call_args.args[0]["enable.auto.commit"])
        client.subscribe.assert_called_once_with([TOPIC])
        client.close.assert_called_once()
        client.commit.assert_not_called()
        self.assertEqual(reconcile([event], {1: [decode_message(msg, TOPIC)]})[0]["offset"], 0)

    def test_invalid_messages_and_shutdown_on_failure(self):
        event = fixture()[0]
        for key, payload, category in (
            (b"1:10", b"{", "invalid_json"),
            (b"1:10", json.dumps({**event, "schema_version": 2}).encode(), "unsupported_schema"),
            (b"2:20", encode(event), "invalid_key"),
        ):
            client = Mock()
            client.poll.return_value = FakeMessage(key, payload, 8)
            with self.subTest(category=category), self.assertRaises(InvalidMessage) as caught:
                with RatingConsumer(BROKER, TOPIC, GROUP, factory=lambda _: client) as consumer:
                    consumer.poll_validated(0.5)
            self.assertEqual((caught.exception.category, caught.exception.offset), (category, 8))
            client.close.assert_called_once()

    def test_timeout_closes_without_committing(self):
        client = Mock()
        client.poll.side_effect = sleep
        with self.assertRaises(PollTimeout):
            with RatingConsumer(BROKER, TOPIC, GROUP, factory=lambda _: client) as consumer:
                consumer.poll_validated(0.01)
        self.assertLessEqual(client.poll.call_args.args[0], 0.01)
        client.close.assert_called_once()
        client.commit.assert_not_called()


@unittest.skipUnless(importlib.util.find_spec("confluent_kafka"), "Optional Kafka client is absent")
class PinnedClientTests(unittest.TestCase):
    def test_client_and_lifecycle_api(self):
        import confluent_kafka

        self.assertEqual(confluent_kafka.__version__, "2.16.2")
        self.assertTrue(callable(confluent_kafka.Producer.close))
        self.assertTrue(callable(confluent_kafka.Consumer.close))
        self.assertTrue(confluent_kafka.libversion()[0])
