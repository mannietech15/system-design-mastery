"""Run the payment system: double charges, unknown outcomes, and the nightly reconciliation."""

from __future__ import annotations

import random

from payment_service import CardProvider, PaymentService

ORDERS, PRICE = 2_000, 4_999  # cents: every order is $49.99
API_LOSS = 0.2  # share of the API's replies to the shop that are lost, so the shop retries
PROVIDER_LOSS = 0.05, 0.05  # share of the worker's requests, and of the provider's replies, lost
CRASH = 0.05  # chance a worker dies after the provider charged, before the ledger records it
VISIBILITY = 30.0  # seconds before an unacked charge job is handed out again


class SimulatedClock:
    """Time only moves when the demo says so, so every run prints the same numbers."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def run(api_keys: bool, provider_keys: bool, timeout_means_failed: bool = False
        ) -> PaymentService:
    """Every order through the system, then every job drained. Same seeds for every design."""
    clock, network, workers = SimulatedClock(), random.Random(1), random.Random(2)
    service = PaymentService(CardProvider(*PROVIDER_LOSS, random.Random(3)), clock, api_keys,
                             provider_keys, timeout_means_failed, VISIBILITY)
    for n in range(ORDERS):
        while True:  # the shop retries with the same key until it hears back
            clock.now += 0.1
            service.pay(f"order-{n}", PRICE, idempotency_key=f"order-{n}")
            if network.random() >= API_LOSS:
                break
    while len(service.jobs):
        while service.work(crashes=lambda: workers.random() < CRASH):
            pass
        clock.now += VISIBILITY + 1  # every unacked job becomes visible again
    return service


def dollars(cents: int) -> str:
    return f"${cents / 100:,.2f}"


def main() -> None:
    print("SIMULATION: an in-memory payment system built from chapters 06, 13 and 14\n")
    print(f"[1/3] {ORDERS:,} orders of {dollars(PRICE)}. Lost: {API_LOSS:.0%} of the API's "
          f"replies to the shop,")
    print(f"      {PROVIDER_LOSS[0]:.0%} of charge requests and {PROVIDER_LOSS[1]:.0%} of the "
          f"provider's replies. {CRASH:.0%} of the time a worker")
    print("      dies after the charge, before recording it. Each of these means a retry.")
    print(f"      {'idempotency keys':<26}{'payments':>9}{'orders charged 2+ times':>25}"
          f"{'overcharged':>13}")
    services = {}
    for label, api, provider in (("none", False, False), ("shop to API only", True, False),
                                 ("shop to API to provider", True, True)):
        service = services[label] = run(api, provider)
        extra = service.reconcile()["charged twice"]
        orders = len({charge.order for charge in extra})
        print(f"      {label:<26}{len(service.order_of):>9,}{orders:>25,}"
              f"{dollars(sum(c.amount for c in extra)):>13}")
    print()

    guessed = run(True, True, timeout_means_failed=True)
    wrong = guessed.reconcile()["charged, marked failed"]
    failed = sum(guessed.status(p) == "Failed" for p in guessed.order_of)
    print("[2/3] The provider didn't answer. Did the charge happen? Two ways to handle it:")
    print(f"      call it a failure:          {failed:,} orders marked failed; "
          f"{len(wrong):,} of those customers were charged")
    retried = services["shop to API to provider"].reconcile()
    print(f"      retry it with the same key: {sum(len(v) for v in retried.values())} "
          "mismatches: a lost request is resent, a lost reply replayed\n")

    worst = services["none"]
    before = worst.reconcile()
    history = {p: worst.ledger.read(p) for p in worst.order_of}  # to prove nothing is edited
    for charges in before.values():
        for charge in charges:
            worst.refund(charge)
    refunded = sum(charge.amount for charges in before.values() for charge in charges)
    streams = list(worst.order_of) + [worst.refund_stream(charge)  # refunds have their own
                                      for charges in before.values() for charge in charges]
    events_after = sum(len(worst.ledger.read(stream)) for stream in streams)
    kept = all(worst.ledger.read(p)[:len(old)] == old for p, old in history.items())
    events_before = sum(len(old) for old in history.values())
    print("[3/3] Nightly reconciliation on the no-keys system: refund every charge the ledger "
          "can't explain")
    print(f"      before: {sum(len(v) for v in before.values()):,} unexplained charges; "
          f"refunded {dollars(refunded)}")
    print(f"      after:  {sum(len(v) for v in worst.reconcile().values())} unexplained charges; "
          f"ledger grew from {events_before:,} to {events_after:,} events, "
          f"{'none edited' if kept else 'SOME EDITED'}")
    print()
    twice = {label: len({c.order for c in service.reconcile()["charged twice"]})
             for label, service in services.items()}
    twice["none"] = len({c.order for c in before["charged twice"]})  # counted before refunds
    print(f"RESULT: orders charged more than once: {twice['none']:,} without keys, "
          f"{twice['shop to API only']:,} with keys at the API alone,")
    print(f"        {twice['shop to API to provider']} with the same key passed on to the "
          f"provider. Calling a timeout a failure")
    print(f"        charged {len(wrong):,} customers for failed orders. Reconciling refunded "
          f"all {sum(len(v) for v in before.values()):,} extra charges.")

if __name__ == "__main__":
    main()
