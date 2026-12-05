# Mock Interview 5 · Design a Payment System

> "Design the payment backend for an online store: customers pay for orders with a card."

Want to see the core of this design run? [Design 03: payment system](../designs/03-payment-system/) sends 2,000 orders through lost replies and crashing workers, and shows why the idempotency key must reach the card provider, why a timeout is not a failure, and how reconciliation catches what slips through.

## 1. Clarify (5 min)

- **Do we move money ourselves?** *No: we call a payment provider (a Stripe-like API) to charge cards.*
- **Volume?** *Assume 1 million payments a day, with 10x peaks on sale days.*
- **The non-negotiables?** *Never charge twice, never lose a payment, keep a full audit trail.*

## 2. Estimate (5 min)

- **Average:** 1 million / 86,400 s is about **12 payments per second**. **Peak:** about **116 per second**.
- **Idempotency keys:** 1 million a day, kept for at least 24 hours, at about 200 bytes each: **200 MB**. Small.

Volume is modest. The design is about **correctness under failure**, not scale.

## 3. API and data (5 min)

- `POST /payments {order_id, amount, currency}` with header `Idempotency-Key: <uuid>`
- Ledger events: `PaymentRequested`, `PaymentSucceeded`, `PaymentFailed`, `Refunded`, per order.
- `idempotency_keys(key PRIMARY KEY, params_hash, response, created_at)`

## 4. High-level design (10 min)

```
client --(Idempotency-Key)--> payments API --> idempotency table (claim key)
                                   |
                                   +--> event-sourced ledger (append PaymentRequested)
                                   +--> queue --> payment worker --> card provider
                                                       |
                                                       +--> ledger (PaymentSucceeded / Failed)
```

## 5. Deep dives (15 min)

**Never charge twice.** ([chapter 13](../13-idempotency-and-retries/))
The client creates one key per order and reuses it on every retry. The server claims the key *before* charging, replays the stored result for a repeat, and rejects the same key with different parameters. In the chapter 13 demo, lost replies charged 181 customers twice without keys and none with them. Pass the same key to the card provider, so a crash between "charged" and "saved" can't double-charge either.

**Never lose a payment.** ([chapter 06](../06-message-queue/))
Card calls go through a queue with at-least-once delivery. A crashed worker's message reappears after the visibility timeout, and failures that never succeed go to a dead-letter queue for a human. Since delivery is at least once, the worker must be idempotent too.

**The ledger.** ([chapter 14](../14-event-sourcing/))
Store payments as an event-sourced ledger: append-only, never updated. The balance and status are projections, and every change has a record of why. Use optimistic concurrency per order: in the chapter 14 demo, two servers acting on the same version overdrew an account without the check, and with it the second decision was refused.

**The ledger database must not lose a confirmed payment.** ([chapter 19](../19-database-replication/))
Replicate the ledger, and choose the mode on purpose. In the chapter 19 demo, the primary crashed and a replica was promoted: asynchronous replication lost 3 writes the client had already been told were saved. Semi-synchronous lost 0, until the one replica that had acknowledged them died too, and then it lost 27. Fully synchronous lost 0 but averaged 243 ms per write instead of 13. At 116 payments a second, the extra milliseconds of semi-sync are easy to justify, and the 27-write case is the argument for letting more than one replica acknowledge.

**Exactly one worker per payment.** ([chapter 09](../09-distributed-lock/))
If you add locking (say, to reconcile an order), a paused worker can outlive its lease. Use fencing tokens, or rely on the idempotency key and version checks, which protect you even when locks fail.

**Finding why checkout is slow or failing.** ([chapter 24](../24-distributed-tracing/))
A payment crosses the API, the idempotency table, the ledger, a queue and the provider. Propagate a trace ID through all of them, including inside queue messages, and read the critical path: in the chapter 24 demo, halving a service off the critical path saved 0 ms, while halving one on it saved 29 ms. Sample with care: deciding at the start to keep 10% of traces kept only 4 of 34 failed requests, while deciding after each trace finished kept all 34. For payments, keep every failed trace.

## 6. Follow-ups you'll get

1. **"The provider times out. Did the charge happen?"** Unknown. Retry with the same idempotency key, or query the provider's status by key. Never retry with a new key.
2. **"How do you reconcile with the provider?"** A daily job compares your ledger with the provider's report, and alerts on mismatches.
3. **"Refunds?"** A new `Refunded` event, never an edit of the original.
4. **"How do you handle the sale-day peak?"** The queue absorbs bursts. Scale workers, and rate-limit calls to the provider to stay under its limits.

## 7. Red flags interviewers notice

- Retrying payments without idempotency keys.
- Updating a `balance` column in place with no history.
- Charging the card inside the web request with no queue or recovery path.
- Claiming exactly-once delivery instead of explaining idempotency.
