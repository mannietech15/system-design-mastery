"""Design a payment system, end to end: never charge twice, never lose a payment, reconcile.

SIMULATION: the card provider is an object, the network is method calls that may "lose" a
reply, and time is a number the caller moves forward. What's real is the logic, and three
chapters are imported unchanged:

    pay:     shop -> payments API: retries deduplicated by Idempotency-Key (chapter 13)
             -> ledger: a Requested event (chapter 14) -> a charge job on a queue (chapter 06)
    charge:  worker takes the job -> card provider -> ledger: Succeeded -> ack the job
             any crash or timeout before the ack: the job comes back and is tried again
    check:   reconcile the ledger against the provider's own list of charges; refund extras

Terms used below:
    provider        - the Stripe-like company that actually moves money. We only ask it to.
    ledger          - our append-only record of what happened to every payment. Never edited:
                      a refund is a new event, not a change to an old one.
    reconciliation  - comparing two independent records of the same money (ours and the
                      provider's) and explaining every difference.
"""

from __future__ import annotations

import random
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

# Import the chapters, never copy them. Their folders aren't packages (names start with
# digits), so each one goes on the import path. parents[2] is the repo root.
REPO = Path(__file__).resolve().parents[2]
for chapter in ("06-message-queue", "13-idempotency-and-retries", "14-event-sourcing"):
    sys.path.insert(0, str(REPO / chapter))
from event_sourcing import ConcurrencyError, EventStore  # noqa: E402
from idempotency import IdempotencyStore  # noqa: E402
from message_queue import Queue  # noqa: E402

Clock = Callable[[], float]


class ProviderTimeout(Exception):
    """No reply from the provider. The charge may or may not have happened."""


@dataclass(frozen=True)
class Charge:
    id: str
    order: str
    payment: str  # our payment ID, sent as metadata so reconciliation can match it up
    amount: int  # in cents: money is never a float


class CardProvider:
    """SIMULATION of a Stripe-like API: honours Idempotency-Key; the network loses messages."""

    def __init__(self, lost_requests: float, lost_replies: float, rng: random.Random) -> None:
        self._lost_requests, self._lost_replies, self._rng = lost_requests, lost_replies, rng
        self._by_key: dict[str, Charge] = {}
        self.charges: list[Charge] = []  # the provider's own records: the other half of a recon
        self.refunded: set[str] = set()

    def charge(self, key: str, order: str, payment: str, amount: int) -> Charge:
        # To the caller both losses look the same: no answer. Only one of them charged.
        if self._rng.random() < self._lost_requests:
            raise ProviderTimeout(key)
        charge = self._by_key.get(key)
        if charge is None:
            charge = Charge(f"ch_{len(self.charges) + 1}", order, payment, amount)
            self._by_key[key] = charge
            self.charges.append(charge)  # the money moves here, whatever happens to the reply
        elif (charge.order, charge.amount) != (order, amount):
            raise ValueError(f"key {key!r} was used with different parameters")
        if self._rng.random() < self._lost_replies:
            raise ProviderTimeout(key)
        return charge  # a repeated key gets the original charge back, not a new one

    def refund(self, charge: Charge) -> None:
        self.refunded.add(charge.id)


class PaymentService:
    """The payments API, its ledger, its job queue and its worker."""

    def __init__(self, provider: CardProvider, clock: Clock, api_keys: bool = True,
                 provider_keys: bool = True, timeout_means_failed: bool = False,
                 visibility_timeout: float = 30.0) -> None:
        self.provider = provider
        self.api_keys, self.provider_keys = api_keys, provider_keys  # False: the demo's bugs
        self.timeout_means_failed = timeout_means_failed
        # 24 hours, the minimum Stripe documents for keeping its own keys.
        self._requests = IdempotencyStore(ttl_seconds=24 * 3600, clock=clock)
        # One stream per payment, and one per refunded charge.
        self.ledger = EventStore(kinds=("Requested", "Succeeded", "Failed", "Refunded"))
        self.jobs = Queue("charge-jobs", visibility_timeout, clock=clock)
        self.order_of: dict[str, str] = {}  # payment ID -> order

    def pay(self, order: str, amount: int, idempotency_key: str) -> str:
        """POST /payments. Returns the payment ID; a retry with the same key gets the same one."""
        # Whole cents only, checked before anything is recorded: a job for 10.5 would crash the
        # worker's int() on every redelivery, a poison job that leaves the payment pending
        # forever. bool is a subclass of int, so True would otherwise pass as 1 cent.
        if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
            raise ValueError(f"amount must be a positive whole number of cents, got {amount!r}")
        if not self.api_keys:
            return self._create(order, amount)
        return self._requests.handle(idempotency_key, {"order": order, "amount": amount},
                                     lambda: self._create(order, amount))

    def _create(self, order: str, amount: int) -> str:
        payment = f"pay_{len(self.order_of) + 1}"
        self.order_of[payment] = order
        self.ledger.append(payment, "Requested", amount, expected_version=0)
        # Charge later, off the request path: the shop gets "accepted" now, and a slow or
        # failing provider can't hold the shop's request open or lose the payment.
        self.jobs.send(f"{payment} {amount}")
        return payment

    def status(self, payment: str) -> str:
        events = self.ledger.read(payment)
        if not events:
            raise KeyError(f"unknown payment {payment!r}")
        return events[-1].kind  # a projection: state derived from events

    def work(self, crashes: Callable[[], bool] = lambda: False) -> bool:
        """Take one visible job and settle it. False if there was none."""
        job = self.jobs.receive()
        if job is None:
            return False
        payment, amount_text = job.body.split()
        amount, version = int(amount_text), len(self.ledger.read(payment))
        if self.status(payment) != "Requested":
            self.jobs.delete(job.receipt)  # settled by an earlier attempt: at-least-once
            return True
        # THE key decision: the payment's own ID makes every attempt the same charge. A fresh
        # key per attempt asks the provider for a new charge each time the job comes back.
        key = payment if self.provider_keys else f"{payment}/attempt-{job.receive_count}"
        try:
            self.provider.charge(key, self.order_of[payment], payment, amount)
        except ProviderTimeout:
            if self.timeout_means_failed:  # a guess, and wrong whenever the charge went through
                self.ledger.append(payment, "Failed", amount, expected_version=version)
                self.jobs.delete(job.receipt)
            return True  # otherwise leave the job: it comes back and retries with the same key
        if crashes():
            return True  # died after charging, before recording: the job comes back
        try:
            # The version check (chapter 14): if another worker recorded this payment since
            # we read it (the job came back while we waited), don't record the money twice.
            self.ledger.append(payment, "Succeeded", amount, expected_version=version)
        except ConcurrencyError:
            pass  # its event stands; if it disagrees with ours, reconciliation will say so
        self.jobs.delete(job.receipt)
        return True

    def reconcile(self) -> dict[str, list[Charge] | list[str]]:
        """Compare both records. Missing charges are identified by ledger payment ID."""
        succeeded = {p: e.amount for p in self.order_of for e in self.ledger.read(p)
                     if e.kind == "Succeeded"}
        paid = {self.order_of[p] for p in succeeded}
        # A refunded charge is still evidence that the provider took the payment.
        recorded = {c.payment for c in self.provider.charges}
        missing = [p for p in succeeded if p not in recorded]
        kept: set[str] = set()
        problems: dict[str, list[Charge]] = {"charged twice": [], "charged, marked failed": [],
                                             "charged, still pending": [], "amount mismatch": []}
        for charge in self.provider.charges:
            if charge.id in self.provider.refunded:
                continue
            if self.status(charge.payment) == "Requested":
                # A worker died before recording this charge, and its job will come back. Not
                # an extra charge yet: look again once the payment has settled.
                problems["charged, still pending"].append(charge)
                continue
            if charge.payment in succeeded and charge.amount != succeeded[charge.payment]:
                problems["amount mismatch"].append(charge)
                continue  # investigate the amount rather than automatically refunding it
            if charge.order not in paid:
                problems["charged, marked failed"].append(charge)
            elif charge.order in kept:
                problems["charged twice"].append(charge)
            kept.add(charge.order)
        return {**problems, "missing charge": missing}

    def refund(self, charge: Charge) -> None:
        """Give one charge's money back, once, however often this is called.

        A refund belongs to a charge, not a payment (a payment charged twice keeps one charge),
        so it gets the charge's own stream. Expected version 0 makes the ledger itself refuse a
        second refund, for good, where an idempotency key would be forgotten after a day."""
        if self.order_of.get(charge.payment) != charge.order:
            raise KeyError(f"charge {charge.id} is for a payment this ledger doesn't know")
        stream = self.refund_stream(charge)
        if self.ledger.read(stream):
            return  # refunded and recorded already
        if self.status(charge.payment) == "Requested":
            # The job's retry would get this same charge back from the provider and record
            # Succeeded, for money the customer no longer paid.
            raise ValueError(f"payment {charge.payment} is still pending: settle it first")
        self.provider.refund(charge)  # before recording: a crash here is safe to retry
        try:
            self.ledger.append(stream, "Refunded", charge.amount, expected_version=0)
        except ConcurrencyError:
            pass  # a concurrent call recorded the same refund first

    @staticmethod
    def refund_stream(charge: Charge) -> str:
        return f"refund/{charge.id}"  # one stream per refunded charge
