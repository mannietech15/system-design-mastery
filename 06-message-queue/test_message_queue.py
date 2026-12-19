"""Tests for message_queue.py. Time is a FakeClock moved by hand."""

from __future__ import annotations

import random
import unittest

from message_queue import Queue, Topic


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class QueueTest(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = FakeClock()
        self.queue = Queue("q", visibility_timeout=10, clock=self.clock)

    def test_messages_come_out_oldest_first(self) -> None:
        for body in ("a", "b", "c"):
            self.queue.send(body)
        self.assertEqual([self.queue.receive().body for _ in range(3)], ["a", "b", "c"])

    def test_explicit_id_is_reserved_until_ack(self) -> None:
        self.queue.send("first", message_id="q-1")
        held = self.queue.receive()
        with self.assertRaises(ValueError):
            self.queue.send("duplicate", message_id=held.id)
        self.assertNotEqual(self.queue.send("automatic"), held.id)
        self.assertTrue(self.queue.delete(held.receipt))
        self.assertEqual(self.queue.send("reused", message_id=held.id), held.id)

    def test_queues_on_one_topic_can_share_a_dead_letter_queue(self) -> None:
        # Both copies have the same id. Parking the second must not fail, or it would block
        # every message behind it.
        parked = Queue("dead", 10, clock=self.clock)
        topic = Topic("orders")
        queues = [Queue(name, 10, max_receives=1, dead_letter=parked, clock=self.clock)
                  for name in ("billing", "email")]
        for queue in queues:
            topic.subscribe(queue)
        bad = topic.publish("bad")
        topic.publish("good")
        for queue in queues:
            self.assertEqual(queue.receive().body, "bad")
        self.clock.now += 10
        self.assertEqual([queue.receive().body for queue in queues], ["good", "good"])
        copies = [parked.receive(), parked.receive()]
        self.assertEqual([copy.id for copy in copies], [bad, bad])
        self.assertEqual([parked.delete(copy.receipt) for copy in copies], [True, True])
        self.assertEqual(len(parked), 0)

    def test_empty_queue_returns_none(self) -> None:
        self.assertIsNone(self.queue.receive())

    def test_a_received_message_is_hidden_not_removed(self) -> None:
        self.queue.send("a")
        self.queue.receive()
        self.assertIsNone(self.queue.receive())  # hidden from everyone else
        self.assertEqual(len(self.queue), 1)  # but still in the queue

    def test_an_acked_message_is_gone_for_good(self) -> None:
        self.queue.send("a")
        self.assertTrue(self.queue.delete(self.queue.receive().receipt))
        self.clock.now = 100
        self.assertIsNone(self.queue.receive())
        self.assertEqual(len(self.queue), 0)

    def test_an_unacked_message_reappears_after_the_timeout(self) -> None:
        # The at-least-once property: a consumer that dies never loses a message.
        self.queue.send("a")
        first = self.queue.receive()
        self.clock.now = 9.9
        self.assertIsNone(self.queue.receive())
        self.clock.now = 10.0
        second = self.queue.receive()
        self.assertEqual((second.id, second.receive_count), (first.id, 2))

    def test_a_stale_receipt_cannot_delete_a_message_someone_else_holds(self) -> None:
        self.queue.send("a")
        old = self.queue.receive()
        self.clock.now = 11
        new = self.queue.receive()
        self.assertFalse(self.queue.delete(old.receipt))
        self.assertTrue(self.queue.delete(new.receipt))

    def test_a_late_ack_still_works_if_nobody_took_the_message_since(self) -> None:
        self.queue.send("a")
        message = self.queue.receive()
        self.clock.now = 50  # past the timeout, but no one else received it
        self.assertTrue(self.queue.delete(message.receipt))

    def test_unknown_receipt_returns_false(self) -> None:
        self.assertFalse(self.queue.delete("r999"))

    def test_empty_receipt_does_not_delete_unreceived_message(self) -> None:
        self.queue.send("charge #1")
        self.assertFalse(self.queue.delete(""))
        self.assertEqual(len(self.queue), 1)
        received = self.queue.receive()
        self.assertIsNotNone(received)
        self.assertEqual(received.body, "charge #1")

    def test_poison_message_moves_to_dead_letter_after_max_receives(self) -> None:
        dlq = Queue("dlq", visibility_timeout=10, clock=self.clock)
        queue = Queue("q", 10, max_receives=2, dead_letter=dlq, clock=self.clock)
        message_id = queue.send("bad")
        for step in range(2):
            self.assertIsNotNone(queue.receive())
            self.clock.now += 10
        self.assertIsNone(queue.receive())  # third attempt: moved instead of delivered
        self.assertEqual((len(queue), len(dlq)), (0, 1))
        self.assertEqual(dlq.receive().id, message_id)  # same id, for tracing

    def test_no_messages_are_lost_when_consumers_crash(self) -> None:
        for seed in range(200):
            with self.subTest(seed=seed):
                rng = random.Random(seed)
                clock = FakeClock()
                dlq = Queue("dlq", 10, clock=clock)
                queue = Queue("q", 10, max_receives=3, dead_letter=dlq, clock=clock)
                sent = [queue.send(str(i)) for i in range(10)]
                held = []
                acknowledged = []

                for _ in range(100):
                    action = rng.choice(("advance", "receive", "ack", "crash"))
                    if action == "advance":
                        clock.now += rng.randint(1, 15)
                    elif action == "receive":
                        message = queue.receive()
                        if message is not None:
                            held.append(message)
                    elif held:
                        # A crash drops the receipt. A late ack may use a stale one.
                        message = held.pop(rng.randrange(len(held)))
                        if action == "ack" and queue.delete(message.receipt):
                            acknowledged.append(message.id)

                # All remaining consumers stop. Let their messages become visible again.
                clock.now += queue.visibility_timeout
                while (message := queue.receive()) is not None:
                    self.assertTrue(queue.delete(message.receipt))
                    acknowledged.append(message.id)
                parked = []
                while (message := dlq.receive()) is not None:
                    parked.append(message.id)
                self.assertCountEqual(acknowledged + parked, sent)

    def test_bad_configuration_raises(self) -> None:
        dlq = Queue("dlq", 10)
        for make in (lambda: Queue("q", 0), lambda: Queue("q", float("nan")),
                     lambda: Queue("q", 10, max_receives=3),
                     lambda: Queue("q", 10, dead_letter=dlq),
                     lambda: Queue("q", 10, max_receives=0, dead_letter=dlq),
                     lambda: Queue("q", 10, max_receives=float("nan"), dead_letter=dlq),
                     lambda: Queue("q", float("inf")),
                     lambda: Queue("q", 10, max_receives=1.5, dead_letter=dlq),
                     lambda: Queue("q", 10, max_receives=True, dead_letter=dlq),
                     lambda: Queue("q", 10, max_receives=float("inf"), dead_letter=dlq)):
            with self.assertRaises(ValueError):
                make()

    def test_a_fractional_timeout_still_works(self) -> None:
        queue = Queue("q", 0.5, clock=self.clock)
        queue.send("job")
        self.assertIsNotNone(queue.receive())
        self.assertIsNone(queue.receive())
        self.clock.now += 0.6
        self.assertIsNotNone(queue.receive())


class TopicTest(unittest.TestCase):
    def test_topic_and_queue_with_same_name_produce_distinct_ids(self) -> None:
        topic, queue = Topic("orders"), Queue("orders", 10)
        topic.subscribe(queue)
        direct = queue.send("direct")
        published = topic.publish("event")
        self.assertNotEqual(direct, published)
        self.assertEqual([queue.receive().id for _ in range(2)], [direct, published])

    def test_fanout_skips_ids_already_used_by_a_subscriber(self) -> None:
        topic = Topic("events")
        first, second = Queue("one", 10), Queue("two", 10)
        topic.subscribe(first)
        topic.subscribe(second)
        reserved = Topic("events").publish("unused")
        second.send("explicit", reserved)
        published = topic.publish("event")
        self.assertNotEqual(published, reserved)
        self.assertEqual(first.receive().id, published)
        self.assertEqual([second.receive().id for _ in range(2)], [reserved, published])

    def test_every_subscriber_gets_its_own_copy_with_the_same_id(self) -> None:
        topic = Topic("t")
        first, second = Queue("a", 10), Queue("b", 10)
        topic.subscribe(first)
        topic.subscribe(second)
        message_id = topic.publish("hello")
        self.assertEqual(first.receive().id, message_id)
        self.assertEqual(second.receive().id, message_id)

    def test_acking_in_one_subscriber_does_not_affect_another(self) -> None:
        topic = Topic("t")
        first, second = Queue("a", 10), Queue("b", 10)
        topic.subscribe(first)
        topic.subscribe(second)
        topic.publish("hello")
        first.delete(first.receive().receipt)
        self.assertEqual(len(second), 1)

    def test_double_subscribe_raises(self) -> None:
        topic, queue = Topic("t"), Queue("a", 10)
        topic.subscribe(queue)
        with self.assertRaises(ValueError):
            topic.subscribe(queue)


if __name__ == "__main__":
    unittest.main()
