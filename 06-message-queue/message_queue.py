"""A message queue with at-least-once delivery, a dead-letter queue, and pub/sub fan-out.

A *message queue* lets one part of a system (the *producer*) hand work to another (the
*consumer*) without waiting for it. The producer drops a message in; a consumer takes it out
later. If the consumer is slow or down, messages wait instead of being lost.

Reading order:
    1. Message  - the body plus delivery bookkeeping.
    2. Queue    - send, receive, delete. The key idea: receive HIDES a message, it doesn't
                  remove it. Only delete (an *acknowledgement*, or ack) removes it.
    3. Topic    - publish once, copy into every subscribed queue (*fan-out*).

Terms used below:
    visibility timeout - how long a received message stays hidden. If the consumer doesn't
                         delete it in time, it's assumed dead and the message reappears.
    receipt            - a fresh token handed out with every receive. Deleting needs the
                         latest one, so a consumer that lost its claim can't delete the message.
    dead-letter queue  - where a message goes after failing too many times, so one bad
                         message can't block or loop forever.
    at-least-once      - every message is processed, but possibly more than once.
"""

from __future__ import annotations

import itertools
import time
from dataclasses import dataclass
from typing import Callable

Clock = Callable[[], float]


@dataclass
class Message:
    id: str
    body: str
    receive_count: int = 0
    visible_at: float = 0.0
    receipt: str = ""


class Queue:
    def __init__(self, name: str, visibility_timeout: float, max_receives: int | None = None,
                 dead_letter: Queue | None = None, clock: Clock = time.monotonic) -> None:
        if visibility_timeout <= 0:
            raise ValueError(f"visibility_timeout must be > 0, got {visibility_timeout}")
        if (max_receives is None) != (dead_letter is None):
            raise ValueError("max_receives and dead_letter must be set together")
        if max_receives is not None and max_receives < 1:
            raise ValueError(f"max_receives must be >= 1, got {max_receives}")
        self.name = name
        self.visibility_timeout = visibility_timeout
        self.max_receives = max_receives
        self.dead_letter = dead_letter
        self._clock = clock
        self._messages: list[Message] = []  # oldest first
        self._ids = itertools.count(1)
        self._receipts = itertools.count(1)

    def send(self, body: str, message_id: str | None = None) -> str:
        # A caller may pass its own id (a Topic does, so every copy shares one id).
        message = Message(id=message_id or f"{self.name}-{next(self._ids)}", body=body)
        self._messages.append(message)
        return message.id

    def receive(self) -> Message | None:
        """Hand out the oldest visible message and hide it for `visibility_timeout` seconds."""
        now = self._clock()
        # A linear scan keeps this readable. Real queues keep visible messages in their own
        # structure so receive doesn't touch hidden ones.
        for message in list(self._messages):
            if message.visible_at > now:
                continue  # someone else is working on it
            if self.max_receives is not None and message.receive_count >= self.max_receives:
                # It has failed max_receives times already: park it instead of retrying forever.
                assert self.dead_letter is not None  # guaranteed by __init__
                self._messages.remove(message)
                self.dead_letter.send(message.body, message.id)
                continue
            message.receive_count += 1
            message.visible_at = now + self.visibility_timeout
            message.receipt = f"r{next(self._receipts)}"  # earlier receipts are now stale
            return Message(message.id, message.body, message.receive_count,
                           message.visible_at, message.receipt)  # a copy, not our record
        return None

    def delete(self, receipt: str) -> bool:
        """Acknowledge a message. False if the receipt is empty or stale (the message was never
        received, was handed out again, or was already deleted): that consumer has no claim and
        must not remove it."""
        if not receipt:
            return False
        for message in self._messages:
            # Only the LATEST receipt counts. A late consumer may still ack if nobody else has
            # taken the message since; once it's handed out again, the old receipt is dead.
            if message.receipt == receipt:
                self._messages.remove(message)
                return True
        return False

    def __len__(self) -> int:
        return len(self._messages)


class Topic:
    """Publish once; every subscribed queue gets its own copy and consumes at its own pace."""

    def __init__(self, name: str) -> None:
        self.name = name
        self._subscribers: list[Queue] = []
        self._ids = itertools.count(1)

    def subscribe(self, queue: Queue) -> None:
        if queue in self._subscribers:
            raise ValueError(f"{queue.name} is already subscribed to {self.name}")
        self._subscribers.append(queue)

    def publish(self, body: str) -> str:
        message_id = f"{self.name}-{next(self._ids)}"
        for queue in self._subscribers:
            queue.send(body, message_id)
        return message_id
