"""Demo: fan-out, a worker crash, a late ack, and a poison message.

SIMULATION: queues live in memory, "workers" are plain function calls, and time is a clock we
move by hand. Charging a card is a counter going up. Output is the same on every run.
"""

from __future__ import annotations

from message_queue import Queue, Topic

TIMEOUT = 30.0  # visibility timeout, in simulated seconds


class SimulatedClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def main() -> None:
    clock = SimulatedClock()
    print("SIMULATION: in-memory queues, simulated workers and a simulated clock")
    print()

    orders = Topic("orders")
    email = Queue("email", TIMEOUT, clock=clock)
    billing = Queue("billing", TIMEOUT, clock=clock)
    orders.subscribe(email)
    orders.subscribe(billing)
    for n in range(1, 4):
        orders.publish(f"order {n}")
    print("[1/3] Publish 3 orders to a topic with 2 subscribed queues")
    print(f"      email queue: {len(email)} messages, billing queue: {len(billing)} messages.")
    print("      Each subscriber gets its own copy and reads at its own pace.")
    print()

    print(f"[2/3] Billing worker A takes all 3 at t=0 (timeout {TIMEOUT:.0f} s), charges them,")
    print("      acks only the first, then crashes")
    charges: dict[str, int] = {}
    taken = [billing.receive() for _ in range(3)]
    for message in taken:
        charges[message.id] = charges.get(message.id, 0) + 1
    billing.delete(taken[0].receipt)
    clock.now = 31.0
    redelivered = []
    while (message := billing.receive()) is not None:
        redelivered.append(message)
    print(f"      t=31: the other {len(redelivered)} became visible again. Worker B takes them:")
    for message in redelivered:
        print(f"        {message.id}  receive #{message.receive_count}  receipt {message.receipt}")
    clock.now = 40.0
    late = billing.delete(taken[1].receipt)
    print(f"      t=40: worker A comes back and acks with its old receipt {taken[1].receipt}: "
          f"{'accepted' if late else 'rejected'}")
    if late:
        print("            (nobody took it in between, so A's receipt is still the latest)")
    else:
        print("            (B owns that message now; A must not delete it out from under B)")
    seen = set(charges)  # what an idempotent consumer would have recorded
    duplicates, charged_with_check = 0, 0
    for message in redelivered:
        duplicates += message.id in seen  # without the check, these get charged again
        charged_with_check += message.id not in seen  # with it, only unseen ids are charged
        billing.delete(message.receipt)
    print(f"      Without an idempotency check: {duplicates} cards charged twice. "
          f"With one: {charged_with_check}.")
    print()

    clock.now = 0.0
    dlq = Queue("payments-dlq", TIMEOUT, clock=clock)
    payments = Queue("payments", TIMEOUT, max_receives=3, dead_letter=dlq, clock=clock)
    for body in ("pay 10", "pay ???", "pay 25"):
        payments.send(body)
    print("[3/3] 'pay ???' always fails. max_receives=3, then it goes to the dead-letter queue")
    for _ in range(4):
        outcome = "not received"
        while (message := payments.receive()) is not None:
            if message.body == "pay ???":
                outcome = f"failed, receive #{message.receive_count}"
                continue  # no ack: it will come back after the timeout
            payments.delete(message.receipt)
        print(f"      t={clock.now:>3.0f}: 'pay ???' {outcome:<22} queue {len(payments)}, "
              f"dead-letter {len(dlq)}")
        clock.now += TIMEOUT + 1
    print()
    print(f"RESULT: a crash before the ack meant {duplicates} messages were delivered twice;")
    print("        only idempotent processing made that safe. The stale receipt could not")
    print("        delete a message another worker owned, and the poison message left the")
    print(f"        queue after {payments.max_receives} receives instead of looping forever.")


if __name__ == "__main__":
    main()
