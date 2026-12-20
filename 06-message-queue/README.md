# 06 · Message Queue

> Hand work off without waiting for it, and never lose it, even when the worker crashes halfway.

![Fan-out and the life of one message](../assets/06-message-queue.svg)

## The problem

When a customer places an order, you need to charge their card, send a confirmation email, and update inventory. Doing all of it inside the web request makes checkout slow, and if the email service is down, checkout fails for a reason the customer doesn't care about.

A **message queue** decouples the two sides. The web request (the **producer**) drops an "order placed" message into a queue and returns immediately. Separate **consumers** (workers) pick messages up and do the work at their own pace. If a worker is down, messages simply wait.

The hard part is what happens when a worker takes a message and then crashes. Was the card charged or not?

## How it works

**Receiving hides a message; it doesn't remove it.** When a worker receives a message, the queue hides it from other workers for a while, the **visibility timeout**. The worker does the job and then **deletes** the message. That delete is the **acknowledgement** (ack) that says "done".

If the worker crashes before acking, the timeout runs out and the message becomes visible again for another worker. Nothing is lost. That's **at-least-once delivery**: every message is processed, but some *more than once*. Your consumer must be **idempotent**, meaning processing the same message twice has the same effect as processing it once. The usual way is to record processed message IDs and skip repeats.

**Receipts stop zombie workers.** Each receive hands out a fresh **receipt** token, and deleting requires the *latest* one. Picture worker A taking a message, freezing for 40 seconds (a long garbage-collection pause), then waking up and acking. Meanwhile the message timed out and worker B is now processing it. Without receipts, A's late ack would delete the message out from under B. With them, A's receipt is stale and the delete is refused.

**Poison messages go to a dead-letter queue.** Some messages can never succeed, like an order with a malformed amount. Without a limit, such a message cycles forever: received, fails, times out, received again. After `max_receives` attempts, the queue moves it to a separate **dead-letter queue** (DLQ) for a human to inspect.

**Pub/sub fan-out.** A **topic** copies each published message into every subscribed queue. The email workers and billing workers each get their own copy, and each acks independently.

## The code

All in [message_queue.py](message_queue.py):

- [`receive`](message_queue.py#L85-L104): finds the oldest visible message, bumps its receive count, sets `visible_at = now + timeout`, and issues a new receipt. That makes every earlier receipt stale. It returns a *copy*, so a consumer can't edit the queue's record by accident.
- [Lines 93-98](message_queue.py#L93-L98): the dead-letter move, checked *before* handing the message out again.
- [`delete`](message_queue.py#L106-L118): succeeds only with the latest receipt. A late ack still works if nobody else has taken the message since, which avoids a pointless duplicate.
- [`Topic.publish`](message_queue.py#L137-L145): one ID, many copies, so consumers in different queues can trace the same event.

## Run it

```bash
python demo.py
python -m unittest
```

The demo is a simulation: queues live in memory, workers are function calls, time is a clock moved by hand, and "charging a card" is a counter. Real output:

![Animated recording of python demo.py](../assets/demos/06-message-queue.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: in-memory queues, simulated workers and a simulated clock

[1/3] Publish 3 orders to a topic with 2 subscribed queues
      email queue: 3 messages, billing queue: 3 messages.
      Each subscriber gets its own copy and reads at its own pace.

[2/3] Billing worker A takes all 3 at t=0 (timeout 30 s), charges them,
      acks only the first, then crashes
      t=31: the other 2 became visible again. Worker B takes them:
        orders.t2  receive #2  receipt r4
        orders.t3  receive #2  receipt r5
      t=40: worker A comes back and acks with its old receipt r2: rejected
            (B owns that message now; A must not delete it out from under B)
      Without an idempotency check: 2 cards charged twice. With one: 0.

[3/3] 'pay ???' always fails. max_receives=3, then it goes to the dead-letter queue
      t=  0: 'pay ???' failed, receive #1     queue 1, dead-letter 0
      t= 31: 'pay ???' failed, receive #2     queue 1, dead-letter 0
      t= 62: 'pay ???' failed, receive #3     queue 1, dead-letter 0
      t= 93: 'pay ???' not received           queue 0, dead-letter 1

RESULT: a crash before the ack meant 2 messages were delivered twice;
        only idempotent processing made that safe. The stale receipt could not
        delete a message another worker owned, and the poison message left the
        queue after 3 receives instead of looping forever.
```
<!-- demo-output:end -->

Part 2 is the whole chapter in miniature. Worker A charged three cards but acked only one before crashing, so two messages came back and worker B received them again, each now on receive #2. Without a check, two customers are charged twice. When A woke up and tried to ack with receipt `r2`, it was refused, because B had taken that message with receipt `r4`.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`TIMEOUT = 60.0`**: double the visibility timeout. Worker A still crashes at the start, and worker B still looks at t=31. How many cards get charged twice now?
   <details><summary>Answer</summary>

   <!-- predict: TIMEOUT = 30.0  # => TIMEOUT = 60.0  # -->
   ```text
   t=31: the other 0 became visible again. Worker B takes them:
   t=40: worker A comes back and acks with its old receipt r2: accepted
   Without an idempotency check: 0 cards charged twice. With one: 0.
   t=183: 'pay ???' not received           queue 0, dead-letter 1
   ```
   None: at t=31 the messages are still hidden, so B gets nothing, and when A comes back at t=40 its receipt is still the latest, so its ack works. A longer timeout means fewer duplicates from slow workers. The price shows in part 3: work from a worker that really crashed now waits a full minute before anyone retries it, and the poison message takes 183 seconds to reach the dead-letter queue instead of 93. Set the timeout a little above the slowest normal processing time: shorter causes duplicates, longer delays recovery.
   </details>

## Trade-offs

| Delivery guarantee | What can happen | How you get it |
|---|---|---|
| At-most-once | Messages can be lost, never duplicated | Ack *before* processing |
| At-least-once | Never lost, can be duplicated | Ack *after* processing (this chapter) |
| "Exactly-once" | Neither, *as observed by your system* | At-least-once plus an idempotent consumer |

- **Exactly-once delivery across a network isn't really a thing.** If the ack is lost on its way back, the queue can't tell "processed but ack lost" from "never processed". What you *can* build is exactly-once *effect*: at-least-once delivery plus deduplication.
- **The dedup record and the side effect must commit together.** If you charge the card, crash, and *then* record the message ID, the retry charges again. Write the "processed" marker in the same database transaction as the effect, or pass the message ID to the payment provider as an idempotency key (chapter 13).
- **Choosing the visibility timeout.** Too short, and a slow but healthy worker loses its claim mid-job, so a second worker duplicates the work. Too long, and a crashed worker's messages sit hidden for ages. For long jobs, have the worker extend its lease periodically instead of setting a huge timeout.
- **Ordering breaks under retries.** In the demo, if B had processed order 3 before order 2's retry arrived, they'd run out of order. If order matters (for example "account created" before "account updated"), you need per-key ordering, which limits parallelism.
- **What this chapter leaves out:** persistence (these queues die with the process), long polling, batching, and a lease-extension call.

## How it's done in production

- **Amazon SQS** works the way this chapter does. A received message stays in the queue but is hidden for the **visibility timeout**, 30 seconds by default, up to a maximum of 12 hours. If it isn't deleted in time, it becomes visible again. A **redrive policy** with `maxReceiveCount` moves a message to a dead-letter queue after that many receives. SQS standard queues are documented as at-least-once: you might receive a copy of a message again, so AWS tells you to design applications to be idempotent.
- **RabbitMQ** uses acknowledgements on a connection rather than timeouts. With manual acks, any delivery that wasn't acked is automatically requeued when the channel or connection it was delivered on closes. Redelivered messages carry a `redeliver` flag set to `true`, a hint that the consumer may have seen this one before.

## Interview angle

1. "How do you guarantee a message is processed even if the worker crashes?" Don't remove the message on receive. Hide it with a timeout and remove it only on ack. *Likely follow-up:* what's the cost? Duplicates, so consumers must be idempotent.
2. "Can you get exactly-once delivery?" Not over an unreliable network. Explain the lost-ack problem, then describe exactly-once *processing*: at-least-once plus deduplication, committed atomically with the side effect. *Likely follow-up:* where does the deduplication record live? In the same database as the side effect, written in the same transaction, so "processed" and "done" can never disagree. Chapter 13 builds this with idempotency keys.
3. "One bad message keeps failing. What happens?" Without a limit it retries forever and burns capacity. A FIFO queue can block everything behind it. Use a max-receive count and a dead-letter queue, and alert on the DLQ's size. *Likely follow-up:* what do you do with messages in the DLQ? Inspect them, fix the bug or the data, then replay them into the main queue. A dead-letter queue nobody reads is just a slower way to lose messages.
4. "Queue or pub/sub?" A queue is for *work*: each message is handled by one worker. Pub/sub is for *events*: each subscriber gets every message. Most systems combine them, with a topic fanning out to one queue per service. *Likely follow-up:* why not let every service read the topic directly? A queue per service lets each one go down, fall behind and retry without affecting the others, and scale its workers on its own.
5. "Your queue is growing faster than workers drain it. What do you do?" Measure the age of the oldest message, not just the queue length. Then add workers if the work parallelises, slow producers down (back-pressure), or shed low-priority work. *Likely follow-up:* why the oldest message's age rather than the queue length? Length depends on the rate and the work per message; age tells you directly how late the work is, which is what users feel.
6. "How do you keep each customer's events in order but still process in parallel?" Partition by key. All messages for customer X go to the same partition and are handled by one consumer at a time, while different customers are processed in parallel. *Likely follow-up:* what are the costs? One very busy customer is limited to one consumer's speed, and a poison message blocks everything behind it for that key.
7. "Your service updates the database and then publishes an event. It crashes in between. How do you fix it?" Use a transactional outbox. Write the event into an `outbox` table in the same database transaction as the change, and a separate relay reads the outbox, publishes, and marks rows as sent. If the relay crashes after publishing but before marking, the event is published twice, which is why consumers must be idempotent. *Likely follow-up:* why not publish first, then write to the database? Then a crash after publishing announces a change that never happened, which is worse than a duplicate.
8. "The queue-depth alarm fires. Is it a traffic spike or slow consumers?" Compare the enqueue rate with the dequeue rate, and watch the age of the oldest message. If enqueues jumped while dequeues held steady, it is a spike. If dequeues dropped, look at the consumers: processing time per message, errors, and a dependency that got slow. *Likely follow-up:* it's a spike. What's your first move? Check whether the backlog will drain in an acceptable time at the current rate. If not, add workers, and if you can't, shed or delay low-priority work.

## Red flags

What makes an interviewer mark you down on this topic:

- Claiming exactly-once delivery without mentioning idempotent consumers.
- Deleting a message when it's received instead of after it's processed.
- No dead-letter queue, so one poison message retries forever.
- Assuming order is preserved across multiple consumers and retries.

## Challenges

Build these yourself in the chapter's code, then run `python challenges.py`. Its tests fail until each challenge works, and pass when you've got it.

1. **Extend a lease:** let a slow, healthy worker keep its message. *Hint:* find the message by its latest receipt and move `visible_at`; stale receipts change nothing.
2. **Batch receive:** receive up to N messages at once. *Hint:* call `receive()` in a loop until you have N or the queue has nothing visible.

## Go further

- AWS, [Amazon SQS visibility timeout](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-visibility-timeout.html), [dead-letter queues](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-dead-letter-queues.html), and [at-least-once delivery](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/standard-queues-at-least-once-delivery.html).
- RabbitMQ, [Consumer Acknowledgements and Publisher Confirms](https://www.rabbitmq.com/docs/confirms): manual acks, requeueing and the `redeliver` flag.
- Chapter [13 · Idempotency Keys & Retries](../13-idempotency-and-retries/): making the consumer side safe.
