# Design 02 · Chat App

"Design WhatsApp" is one of the most asked system design interview questions, and it hides three traps: ordering, retries and delivery. Each one looks easy until a clock drifts, a phone loses signal or a device crashes. This design runs all three, so you can watch them break the naive answer and leave the right one standing.

It's the runnable companion to the [chat app mock interview](../../interviews/10-chat-app.md). Read that for the full 45-minute answer (requirements, estimates, API, follow-ups); run this to see the core of it work.

## The design

![Ana's phone sends to a chat server, which drops retries and appends to the conversation log, where the sequence number is set. The server puts a small notice in each other member's delivery queue. Each phone reads the log from the last message it shows, and acks the notice only after saving.](../../assets/designs/02-chat-app.svg)

One idea carries the whole design: **the conversation log is the truth, and the delivery queue is only a doorbell.**

- **Send:** the phone attaches a `client_message_id` and reuses it on every resend. The server stores each one once, appends the message to the conversation's log, and gives it the next **sequence number** (1, 2, 3, ... per conversation).
- **Deliver:** every other member gets a tiny **notice** ("conversation `team` has message 7") in their own delivery queue. The text itself is stored once, in the log.
- **Show:** a phone that takes a notice reads the log from the last message it shows, saves what it got, and only then acks the notice.

The queue can hand out a notice twice, or hand them out of order. The phone doesn't care, because it never trusts the notice: it trusts the log.

## Built from two chapters

Nothing here is re-implemented. Each part is imported, unchanged, from the chapter that teaches it:

| Part | Chapter | Its job in this design |
|---|---|---|
| Delivery queues | [06](../../06-message-queue/) | One queue per user, at-least-once: a notice that isn't acked within 30 seconds is handed out again |
| Retry deduplication | [13](../../13-idempotency-and-retries/) | The server stores each `(conversation, sender, client_message_id)` once and returns the stored message for any resend |

The sequence number and the phone's catch-up logic are this design's own code, because they are the design.

## The code

All in [chat_service.py](chat_service.py), 160 lines:

- [Lines 28 to 34](chat_service.py#L28-L34) put the two chapter folders on the import path and import them. If a chapter fixes a bug, this design gets the fix too.
- [`send`](chat_service.py#L86-L98): checks the sender is a member, then runs the append through chapter 13's store, keyed by conversation, sender and `client_message_id`. Two phones may pick the same ID, so the sender is part of the key.
- [`_append`](chat_service.py#L100-L111): the one place a conversation's order is decided: the next sequence number, then one notice per other member.
- [`Phone.sync`](chat_service.py#L138-L149) and [`_catch_up`](chat_service.py#L151-L160): a notice for a message already on screen is dropped; any other notice triggers one log read from the last message shown, which also fills every gap. The ack comes last, so a crash before it means the notice comes back, never that a message is lost.

## Run it

```bash
python demo.py
python -m unittest
```

The demo is a simulation: the servers are one object, the network is method calls, time is a simulated clock, and every loss and crash comes from a fixed seed. Real output:

![Animated recording of python demo.py](../../assets/demos/designs/02-chat-app.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: an in-memory chat app built from chapters 06 and 13

[1/3] 1,000 chats: ana asks on chat-1, ben replies 20 to 500 ms later on chat-2,
      whose clock runs 80 ms behind. Replies sorted ABOVE the question:
      by server timestamp: 116 (11.6%); by sequence number: 0

[2/3] ana sends 2,000 messages; 20% of requests and 20% of replies are lost,
      so her phone resends: 3,101 attempts in all. Messages stored:
      without client_message_id   2,495  (495 duplicates)
      with client_message_id      2,000  (0 duplicates)

[3/3] A group of 100 sends 300 messages. 20 phones are offline for the first half,
      and every phone crashes before acking 5% of the notices it handles
      notices sent: 29,700; handed out: 31,235 (1,535 redelivered after a crash)
      notices already covered by an earlier log read, dropped: 23,562
      log reads: 7,973 (each one fetches every message missing from the screen)
      phones showing every message exactly once, in order: 100 of 100

RESULT: timestamps from two clocks misordered 11.6% of replies; sequence numbers, 0.
        Without deduplication, retries stored 495 duplicate messages; with it, 0.
        1,535 redelivered notices later, 100 of 100 phones show every message once, in order.
```
<!-- demo-output:end -->

What to notice:

- **Part 1: timestamps aren't an order.** Ben answered every question 20 ms or more after it was asked, yet 11.6% of his replies were stamped *before* the question, because his server's clock runs 80 ms behind. Any reply within 80 ms loses: that's 60 of the 480 ms range of reply delays, 12.5%, close to the 11.6% measured. Clocks on different machines always drift a little. The sequence number comes from one counter per conversation, so it got 0 wrong.
- **Part 2: a lost reply, not a lost request, makes the duplicate.** When the request is lost, nothing was stored, and the resend is harmless. When the *reply* is lost, the message was stored but the phone can't know, so it resends. Without `client_message_id`, those resends stored 495 extra messages. With it, the server recognised every one and returned the original.
- **Part 3: the queue is messy, the screens are perfect.** 1,535 notices were handed out a second time because a phone crashed before acking them. Still, all 100 phones show all 300 messages once, in order, because no phone builds its screen from notices.
- **Most notices are redundant, and that's fine.** 23,562 of 31,235 notices were dropped because an earlier log read had already fetched their message. A phone that comes back after 20 messages reads them all with one log read, so the other 19 notices only confirm what it has. Each notice costs one small queue entry, so this redundancy is cheap.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`PAIRS, SKEW = 1_000, 0.010`** (chat-2's clock 10 ms behind instead of 80): how many replies sort above their question now?
   <details><summary>Answer</summary>

   <!-- predict: PAIRS, SKEW = 1_000, 0.080 => PAIRS, SKEW = 1_000, 0.010 -->
   ```text
   by server timestamp: 0 (0.0%); by sequence number: 0
   ```
   None. Every reply comes at least 20 ms after its question, more than the 10 ms skew, so the timestamps happen to get it right. That's the trap: a small skew hides the bug in testing, and it appears in production the day a clock drifts further.
   </details>

2. **`REQUEST_LOSS, REPLY_LOSS = 0.4, 0.0`** (twice the request loss, no reply loss): how many duplicates without `client_message_id`?
   <details><summary>Answer</summary>

   <!-- predict: MESSAGES, REQUEST_LOSS, REPLY_LOSS = 2_000, 0.2, 0.2 => MESSAGES, REQUEST_LOSS, REPLY_LOSS = 2_000, 0.4, 0.0 -->
   ```text
   so her phone resends: 3,351 attempts in all. Messages stored:
   without client_message_id   2,000  (0 duplicates)
   ```
   None, even though the phone needed more attempts than before. Only a lost *reply* leaves a stored message the phone doesn't know about. A lost request leaves nothing behind to duplicate.
   </details>

3. **`CRASH = 0.0`** (phones never crash): how many redeliveries, and how many notices are still dropped as already covered?
   <details><summary>Answer</summary>

   <!-- predict: MEMBERS, GROUP_MESSAGES, OFFLINE, CRASH = 100, 300, 20, 0.05 => MEMBERS, GROUP_MESSAGES, OFFLINE, CRASH = 100, 300, 20, 0.0 -->
   ```text
   notices sent: 29,700; handed out: 29,700 (0 redelivered after a crash)
   notices already covered by an earlier log read, dropped: 21,607
   ```
   No redeliveries, but still 21,607 dropped notices. Stale notices don't come from failures: they come from phones catching up on many messages at once. Crashes only add redeliveries on top.
   </details>

## What this design leaves out

Each of these is a good interview follow-up, and most have a chapter:

- **More than one server per conversation's log.** Here one object holds every log. In production each conversation is owned by one server, so its counter is never assigned in two places. Pick the owner with a hash ring ([chapter 03](../../03-consistent-hashing/)) and shard the stored messages by conversation ([chapter 12](../../12-database-sharding/)), never by time.
- **Reading history from replicas.** If a phone reloads a chat from a replica that hasn't caught up, its own message can vanish. [Chapter 19](../../19-database-replication/)'s read-your-writes token fixes exactly this; the [mock interview](../../interviews/10-chat-app.md) has the numbers.
- **Persistent connections.** Real phones keep a connection open and get notices pushed instead of asking. Balance those long-lived connections by least connections ([chapter 04](../../04-load-balancer/)).
- **A notice per message.** Every notice here names one message. A queue could keep just the newest notice per conversation, since one log read covers them all; part 3 shows how many notices that would save.
- **Presence, receipts, encryption, search, media.** Covered as follow-ups in the [mock interview](../../interviews/10-chat-app.md).
