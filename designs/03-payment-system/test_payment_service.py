from __future__ import annotations

import random
import unittest

from payment_service import CardProvider, Charge, PaymentService, ProviderTimeout
from idempotency import IdempotencyConflict  # importable once payment_service set up the paths


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class ScriptedProvider(CardProvider):
    """A provider whose network fails exactly when the test says: 'request', 'reply' or ''."""

    def __init__(self, losses: list[str]) -> None:
        super().__init__(0.0, 0.0, random.Random(0))
        self.losses = losses

    def charge(self, key: str, order: str, payment: str, amount: int) -> Charge:
        loss = self.losses.pop(0) if self.losses else ""
        if loss == "request":
            raise ProviderTimeout(key)
        charge = super().charge(key, order, payment, amount)
        if loss == "reply":
            raise ProviderTimeout(key)
        return charge


def make(losses: list[str] | None = None, **options: bool
         ) -> tuple[PaymentService, ScriptedProvider, FakeClock]:
    clock, provider = FakeClock(), ScriptedProvider(losses or [])
    return PaymentService(provider, clock, visibility_timeout=30.0, **options), provider, clock


def drain(service: PaymentService, clock: FakeClock) -> None:
    while len(service.jobs):
        while service.work():
            pass
        clock.now += 31


class ApiTest(unittest.TestCase):
    def test_status_of_unknown_payment_raises_key_error(self) -> None:
        service, _, _ = make()
        with self.assertRaisesRegex(KeyError, "pay_999"):
            service.status("pay_999")

    def test_status_tracks_payment_from_request_to_success(self) -> None:
        service, _, clock = make()
        payment = service.pay("order-1", 500, "key-1")
        self.assertEqual(service.status(payment), "Requested")
        drain(service, clock)
        self.assertEqual(service.status(payment), "Succeeded")

    def test_a_retry_with_the_same_key_gets_the_same_payment(self) -> None:
        service, _, _ = make()
        first = service.pay("order-1", 500, "key-1")
        self.assertEqual(service.pay("order-1", 500, "key-1"), first)
        self.assertEqual((len(service.order_of), len(service.jobs)), (1, 1))

    def test_the_same_key_with_another_amount_is_refused(self) -> None:
        service, _, _ = make()
        service.pay("order-1", 500, "key-1")
        with self.assertRaises(IdempotencyConflict):
            service.pay("order-1", 50_000, "key-1")

    def test_without_api_keys_a_retry_is_a_second_payment(self) -> None:
        service, _, _ = make(api_keys=False)
        service.pay("order-1", 500, "key-1")
        service.pay("order-1", 500, "key-1")
        self.assertEqual(len(service.order_of), 2)

    def test_amounts_must_be_positive(self) -> None:
        service, _, _ = make()
        for amount in (0, -500):
            with self.assertRaises(ValueError):
                service.pay("order-1", amount, "key-1")

    def test_amounts_must_be_whole_cents_and_leave_nothing_behind(self) -> None:
        # 10.5 used to be accepted, then crashed the worker on every redelivery of its job.
        for api_keys in (True, False):
            service, _, _ = make(api_keys=api_keys)
            for amount in (10.5, True, "500"):
                with self.subTest(api_keys=api_keys, amount=amount):
                    with self.assertRaises(ValueError) as caught:
                        service.pay("order-1", amount, "key-1")
                    self.assertIn(repr(amount), str(caught.exception))
                    self.assertEqual(service.order_of, {})
                    self.assertEqual(service.ledger.read("pay_1"), [])
                    self.assertEqual(len(service.jobs), 0)
            # The refused call stored nothing under the key, so it is still free to use.
            self.assertEqual(service.pay("order-1", 1050, "key-1"), "pay_1")


class WorkerTest(unittest.TestCase):
    def test_a_payment_is_charged_recorded_and_acked(self) -> None:
        service, provider, clock = make()
        payment = service.pay("order-1", 500, "key-1")
        drain(service, clock)
        self.assertEqual(service.status(payment), "Succeeded")
        self.assertEqual(len(provider.charges), 1)
        self.assertFalse(any(service.reconcile().values()))

    def test_lost_requests_and_replies_still_charge_once(self) -> None:
        for losses in (["request"], ["reply"], ["reply", "request", "reply"]):
            service, provider, clock = make(losses)
            payment = service.pay("order-1", 500, "key-1")
            drain(service, clock)
            with self.subTest(losses=losses):
                self.assertEqual(service.status(payment), "Succeeded")
                self.assertEqual(len(provider.charges), 1)

    def test_a_new_provider_key_per_attempt_charges_again(self) -> None:
        service, provider, clock = make(["reply"], provider_keys=False)
        service.pay("order-1", 500, "key-1")
        drain(service, clock)
        self.assertEqual(len(provider.charges), 2)
        self.assertEqual(len(service.reconcile()["charged twice"]), 1)

    def test_a_crash_after_charging_redelivers_and_charges_once(self) -> None:
        service, provider, clock = make()
        payment = service.pay("order-1", 500, "key-1")
        service.work(crashes=lambda: True)
        self.assertEqual(service.status(payment), "Requested")  # charged, but not recorded
        drain(service, clock)
        self.assertEqual((service.status(payment), len(provider.charges)), ("Succeeded", 1))

    def test_calling_a_timeout_a_failure_is_wrong_when_the_reply_was_lost(self) -> None:
        for loss, charged in (("request", 0), ("reply", 1)):
            service, provider, clock = make([loss], timeout_means_failed=True)
            payment = service.pay("order-1", 500, "key-1")
            drain(service, clock)
            with self.subTest(loss=loss):
                self.assertEqual(service.status(payment), "Failed")
                self.assertEqual(len(provider.charges), charged)
                self.assertEqual(len(service.reconcile()["charged, marked failed"]), charged)

    def test_two_workers_on_one_payment_record_it_once(self) -> None:
        service, provider, clock = make()
        payment = service.pay("order-1", 500, "key-1")
        original = provider.charge

        def slow_charge(key: str, order: str, payment: str, amount: int) -> Charge:
            provider.charge = original  # type: ignore[method-assign]  (only the first is slow)
            clock.now += 31  # slower than the visibility timeout: the job is handed out again
            self.assertTrue(service.work())  # a second worker settles it meanwhile
            return original(key, order, payment, amount)

        provider.charge = slow_charge  # type: ignore[method-assign]
        service.work()
        kinds = [event.kind for event in service.ledger.read(payment)]
        self.assertEqual(kinds, ["Requested", "Succeeded"])
        self.assertEqual((len(provider.charges), len(service.jobs)), (1, 0))


class ReconcileTest(unittest.TestCase):
    def test_success_without_a_provider_charge_needs_review(self) -> None:
        service, provider, _ = make()
        payment = service.pay("order-1", 500, "key-1")
        service.work()
        self.assertFalse(any(service.reconcile().values()))
        provider.charges.clear()
        self.assertEqual(service.reconcile()["missing charge"], [payment])

    def test_wrong_amount_is_not_an_extra_charge_to_refund(self) -> None:
        service, provider, _ = make()
        payment = service.pay("order-1", 500, "key-1")
        service.work()
        wrong = Charge(provider.charges[0].id, "order-1", payment, 450)
        provider.charges[0] = wrong
        report = service.reconcile()
        self.assertEqual(report["amount mismatch"], [wrong])
        self.assertEqual(sum(map(len, report.values())), 1)

    def test_refunds_clear_every_problem_and_keep_the_paid_charge(self) -> None:
        service, provider, clock = make(["reply"], provider_keys=False)
        payment = service.pay("order-1", 500, "key-1")
        drain(service, clock)
        for charge in service.reconcile()["charged twice"]:
            service.refund(charge)
        # The refund belongs to the extra charge: the payment itself still succeeded.
        self.assertFalse(any(service.reconcile().values()))
        self.assertEqual(service.status(payment), "Succeeded")
        self.assertEqual(len(provider.charges) - len(provider.refunded), 1)

    def test_a_charge_still_being_recorded_is_not_refunded(self) -> None:
        # Regression for #193: reconciling between the crash and the retry called this charge
        # "marked failed". Refunding it left a payment marked Succeeded that nobody paid for.
        service, provider, clock = make()
        payment = service.pay("order-1", 500, "key-1")
        service.work(crashes=lambda: True)  # charged, then the worker died
        self.assertEqual(service.reconcile(), {"charged twice": [], "charged, marked failed": [],
                                               "charged, still pending": provider.charges,
                                               "missing charge": [], "amount mismatch": []})
        with self.assertRaisesRegex(ValueError, "pending"):
            service.refund(provider.charges[0])
        drain(service, clock)
        self.assertEqual((service.status(payment), provider.refunded), ("Succeeded", set()))
        self.assertFalse(any(service.reconcile().values()))

    def test_refunding_the_same_charge_twice_records_one_refund(self) -> None:
        # Regression for #39: a retried refund wrote a second Refunded event, so the ledger
        # showed $200 refunded on a $100 charge.
        service, provider, clock = make()
        service.pay("order-1", 100, "key-1")
        drain(service, clock)
        charge = provider.charges[0]
        service.refund(charge)
        service.refund(charge)  # a retry, a double click, a job that ran twice
        refunds = service.ledger.read(service.refund_stream(charge))
        self.assertEqual([(e.kind, e.amount) for e in refunds], [("Refunded", 100)])
        self.assertEqual(provider.refunded, {charge.id})

    def test_each_extra_charge_of_one_payment_is_refunded_once(self) -> None:
        # One payment can have several charges; refunding one must not block the others.
        service, provider, clock = make(["reply", "reply"], provider_keys=False)
        service.pay("order-1", 500, "key-1")
        drain(service, clock)
        extras = service.reconcile()["charged twice"]
        self.assertEqual(len(extras), 2)
        for charge in extras + extras:  # every refund attempted twice
            service.refund(charge)
        self.assertEqual(provider.refunded, {charge.id for charge in extras})
        self.assertTrue(all(len(service.ledger.read(service.refund_stream(c))) == 1
                            for c in extras))

    def test_a_charge_the_ledger_does_not_know_cannot_be_refunded(self) -> None:
        service, provider, _ = make()
        with self.assertRaises(KeyError):
            service.refund(Charge("ch_9", "order-9", "pay_9", 100))
        self.assertEqual(provider.refunded, set())

    def test_the_provider_refuses_a_key_reused_for_another_charge(self) -> None:
        provider = CardProvider(0.0, 0.0, random.Random(0))
        provider.charge("k", "order-1", "pay_1", 500)
        with self.assertRaises(ValueError):
            provider.charge("k", "order-1", "pay_1", 900)

    def test_any_losses_and_crashes_end_with_every_order_charged_once(self) -> None:
        # The property the design exists for, under random losses, crashes and retries.
        for seed in range(20):
            rng, clock = random.Random(seed), FakeClock()
            service = PaymentService(CardProvider(0.2, 0.2, random.Random(seed)), clock)
            for n in range(30):
                while True:
                    service.pay(f"order-{n}", 100 + n, f"key-{n}")
                    if rng.random() >= 0.3:
                        break
                if rng.random() < 0.5:
                    service.work(crashes=lambda: rng.random() < 0.3)
            while len(service.jobs):
                while service.work(crashes=lambda: rng.random() < 0.3):
                    pass
                clock.now += 31
            with self.subTest(seed=seed):
                self.assertEqual(sum(map(len, service.reconcile().values())), 0)
                self.assertEqual(sorted(c.order for c in service.provider.charges),
                                 sorted(f"order-{n}" for n in range(30)))
                self.assertTrue(all(service.status(p) == "Succeeded" for p in service.order_of))


if __name__ == "__main__":
    unittest.main()
