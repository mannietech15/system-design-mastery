# 23 · Stream Processing & Windowing

> Count events per minute on a stream that never ends, where events arrive late and out of order, and decide when a minute's count is done.

![Event time vs processing time, and the life of one window's count](../assets/23-stream-windowing.svg)

## The problem

Your app sends a "tap" event for every button press, and a dashboard shows taps per minute. Easy: keep a counter per minute and publish it when the minute is over.

Except that phones are not servers. A phone in a train tunnel keeps recording taps, then uploads them all ten minutes later when it gets signal back. A slow mobile network delays some taps by half a minute. The server sees events out of order, and some of them very late.

Now two questions have no obvious answer. Does a tap count toward the minute it **happened** in, or the minute it **arrived** in? And if you count by when it happened, how long do you wait for stragglers before publishing a minute's count, given that a stream never ends and there is no point where you've "seen everything"?

## How it works

**Two clocks.** **Event time** is when the event happened, stamped by the device. **Processing time** is when it reached the server. Counting by processing time is simple and fast, but a tap from the tunnel lands in the wrong minute. Counting by event time gives the right answer, if you're willing to wait.

**Windows.** A **window** is a slice of the stream that gets one result. This chapter uses **tumbling windows**: fixed, non-overlapping intervals, here one minute each, `[0, 60)`, `[60, 120)` and so on. (Challenge 1 builds overlapping "sliding" windows; Challenge 2 builds "session" windows.)

**The watermark.** You need a rule for "minute 7 is probably complete". A **watermark** is that rule: a time `W` such that the processor believes it has seen every event older than `W`. A common way to compute it is "the newest event time seen, minus a fixed `max_delay`". When the watermark passes a window's end, the window publishes its first result. A larger `max_delay` catches more stragglers but publishes later.

**Allowed lateness.** A watermark is a guess, and the phone in the tunnel proves it wrong. **Allowed lateness** keeps a window's state around for a while after its first result. A late event in that period updates the count and publishes a **correction**. After it, the state is freed and later events are **dropped**. Without that cutoff, memory grows forever: you'd keep every minute since the stream began.

## The code

All in [stream.py](stream.py):

- [`Event` and `Result`](stream.py#L31-L43): an event carries both clocks; a result says whether it's a first answer or an `update`.
- [`WindowedCount.process`](stream.py#L75-L103): put the event in its window (by event time or processing time), drop it if its window's state is gone ([line 88](stream.py#L88)), publish a correction if the window already fired ([line 92](stream.py#L92)), then move the watermark ([lines 95-100](stream.py#L95-L100)). A fractional delay uses exact decimal subtraction so `0.3 - 0.1` reaches `0.2` and the window can publish on time. A whole-number window size uses plain float arithmetic, which is exact for it; a fractional size like 0.1 uses exact fractions ([lines 81-85](stream.py#L81-L85)), because in floats `0.3 % 0.1` is 0.0999... and an event at 0.3 would land in the window starting at 0.2.
- [`_fire`](stream.py#L110-L120): publish every window the watermark has passed ([line 114](stream.py#L114)), and free state once allowed lateness has expired ([line 118](stream.py#L118)). Window ends come from [`_end`](stream.py#L122-L128), which adds a fractional size exactly too: in floats `0.2 + 0.1` is 0.30000000000000004, so window [0.2, 0.3) would not fire when the watermark reached 0.3.
- [`flush`](stream.py#L105-L108): for a finite input, set the watermark to infinity and fire everything.

Set `max_ahead` in seconds to reject device timestamps too far ahead of arrival time. Rejected events increment `rejected` without moving the watermark. The default is `None` (no limit).

## Run it

```bash
python demo.py
python -m unittest
```

The demo is a simulation: 40,000 taps with seeded random times and delays. 85% arrive within 3 seconds, 12% within 40 seconds, and 3% come from phones that were offline and arrive 2 to 15 minutes late. Real output:

![Animated recording of python demo.py](../assets/demos/23-stream-windowing.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: 40,000 taps over 25 minutes; 3% of them come from phones that were offline
            and arrive 2 to 15 minutes late. Measured: minutes 0 to 19 (31,920 taps)

[1/3] Count by PROCESSING time (when each tap arrived)
      3,148 taps landed in a different minute than they happened in.
      worst minute: 0, happened 1,632, counted 1,450

[2/3] Count by EVENT time. How long to wait for stragglers (max_delay)?
        wait   first result complete   published after   missed
         0 s                 90.95%             0.6 s    2,888
         5 s                 93.51%             5.5 s    2,072
        30 s                 96.68%            30.5 s    1,059
       120 s                 96.95%           120.6 s      974
      Longer waits make results more complete AND later. No wait catches the offline phones.

[3/3] Wait 5 s, then accept late taps for a while (allowed lateness)
       lateness   final counts complete  corrections   missed  minutes in memory
            0 s                 93.51%            0    2,072                  2
          120 s                 96.97%        1,104      968                  4
          600 s                 99.25%        1,833      239                 12
          900 s                100.00%        2,072        0                 17

RESULT: counting by arrival time put 3,148 taps in the wrong minute.
        Waiting 30 s made first results 96.7% complete; accepting 15 minutes of lateness
        made every count exact, by publishing corrections and keeping more minutes in memory.
```
<!-- demo-output:end -->

What to notice:

- **Processing time is wrong in every minute, quietly.** About one tap in ten landed in a different minute than it happened in. Minute 0 was the worst: it lost its late taps to later minutes, and no earlier minute existed to send taps into it.
- **Waiting buys completeness, but with diminishing returns.** Going from no wait to 30 seconds raised the first result from about 91% to about 97% complete. Waiting 120 seconds barely helped, because what's left is the offline phones, and no reasonable wait catches those.
- **Allowed lateness fixes what waiting can't.** Accepting taps up to 15 minutes late made every final count exact, without delaying the first result beyond 5 seconds. The price is visible: thousands of corrections published, and far more minutes held in memory at once.
- **The missed column for "no lateness" equals the corrections for 900 s.** Every tap the first results missed came back later as a correction.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`OFFLINE, OFFLINE_DELAY = 0.0, (120, 900)`**: no phone ever goes offline; taps are only slow (up to 40 s). How long must you wait now?
   <details><summary>Answer</summary>

   <!-- predict: OFFLINE, OFFLINE_DELAY = 0.03, (120, 900) => OFFLINE, OFFLINE_DELAY = 0.0, (120, 900) -->
   ```text
   30 s                 99.75%            30.5 s       80
   120 s                100.00%           120.6 s        0
   120 s                100.00%        1,346        0                  4
   ```
   A 120 s wait now gets every count right the first time, and 30 s gets 99.75%. When you know the worst delay, a watermark that waits that long is enough. Allowed lateness exists for the delays you *can't* bound, like a phone on a 10-hour flight.
   </details>

2. **`OFFLINE_DELAY = (120, 1800)`**: offline phones now upload up to 30 minutes late. Is 15 minutes of allowed lateness still enough?
   <details><summary>Answer</summary>

   <!-- predict: OFFLINE, OFFLINE_DELAY = 0.03, (120, 900) => OFFLINE, OFFLINE_DELAY = 0.03, (120, 1800) -->
   ```text
   900 s                 99.26%        1,837      235                 17
   made every count closer, by publishing corrections and keeping more minutes in memory.
   ```
   No: 235 taps arrive after their minute has been closed for good, and are dropped. Allowed lateness is a promise about how late data can be; break the promise and the counts are wrong without any error. Production systems send those drops to a side output so they're counted somewhere, or reprocess the day in a batch job.
   </details>

## Trade-offs

| Choice | Gain | Cost |
|---|---|---|
| Processing time | Simple, instant, no state to keep | Events counted in the wrong window |
| Event time | Correct windows | You must decide when a window is done |
| Larger `max_delay` | More complete first results | Every result is published later |
| Larger allowed lateness | Late events still count | More memory, and consumers must handle corrections |

- **Corrections change your consumers.** A dashboard can overwrite a number. A system that sends an email when a count crosses a threshold can't take the email back. Decide per consumer whether it reads first results, final results, or every update.
- **Dropped events should go somewhere.** Silently dropping data is the worst default. Send too-late events to a separate stream for auditing or batch repair.
- **One slow source holds everyone back.** If the watermark is computed across all sources, a single stalled partition stops it from advancing, and no window fires. Real systems need a rule for idle sources.
- **What this chapter leaves out:** per-key windows (taps per country), exactly-once state across crashes (see chapters 11 and 13 for the building blocks), and triggers that publish early, speculative results before the watermark.

## How it's done in production

- **Apache Flink** names the two clocks this way: "Event time is the time that each individual event occurred on its producing device." and "Processing time refers to the system time of the machine that is executing the respective operation."
- Flink's watermark: "A Watermark(t) declares that event time has reached time t in that stream". And "Late elements are elements that arrive after the system's event time clock" (the watermark) has already passed their time.
- Flink's watermark docs show the same rule as this chapter's `max_delay`, as a built-in strategy: `WatermarkStrategy.forBoundedOutOfOrderness(Duration.ofSeconds(20))`.

## Interview angle

1. "Design a real-time dashboard of events per minute." Ingest into a log (Kafka-style), window by event time, watermark with a bounded delay, allowed lateness for stragglers, and write results to a store the dashboard reads. *Likely follow-up:* what does the dashboard show for a minute that's still open? A partial count, clearly marked, that updates.
2. "Event time or processing time?" Event time whenever the answer must reflect when things happened (billing, analytics). Processing time when you only care about the system's own load right now, or can't trust device clocks. *Likely follow-up:* can you use both? Yes: event time for the results you report, processing time for alerts about your own pipeline falling behind.
3. "What is a watermark, and what happens if it's too aggressive?" A guess that all older events have arrived. Too aggressive (small delay): results come fast but miss events, which become late or dropped. Too conservative: results are complete but late. *Likely follow-up:* how do you choose the delay? Measure how late events really arrive (arrival time minus event time) and pick a delay that covers most of them. In the demo, 30 s made first results 96.7% complete.
4. "A device's clock is wrong by an hour. What breaks?" Its events land in the wrong windows, and if its time is far ahead it can drag the watermark forward, making everyone else's events late. Clamp or reject timestamps far from the server's time. *Likely follow-up:* why not just use the server's arrival time? It's wrong for events that were delayed or buffered on the device, which is exactly the data event time exists for.
5. "How do you handle events that arrive after the window closed?" Allowed lateness with corrections for a bounded time, then a side stream for anything later, repaired by a batch job. *Likely follow-up:* what do downstream consumers do with corrections? Treat results as updatable: write them keyed by window, so a correction replaces the earlier value instead of adding to it.
6. "Why can't you just keep every window open forever?" State grows without bound. Allowed lateness is the explicit trade between correctness and memory. *Likely follow-up:* how do you choose the allowed lateness? Weigh the cost of a wrong count against the memory for open windows. Billing might keep windows open for days, a live dashboard for minutes.
7. "Tumbling, sliding and session windows: when would you use each?" Tumbling for per-minute reports; sliding for "last 5 minutes, updated every 10 seconds" alerts; sessions for user activity separated by inactivity. *Likely follow-up:* why are session windows harder? Their edges depend on the data: one late event can join two sessions into one.
8. "One partition stops sending events. What happens to your results?" If the watermark is the minimum across partitions, it stops advancing and nothing fires. Detect idle partitions and exclude them from the watermark until they resume. *Likely follow-up:* what's the risk of excluding it? When it resumes with old events, they're late for windows that already closed, so they go down the late-event path.

## Red flags

What makes an interviewer mark you down on this topic:

- Assuming events arrive in order, or on time.
- Not knowing the difference between event time and processing time.
- Keeping window state forever, or dropping late data silently with no record.
- Publishing corrections to a consumer that can't take a result back.

## Challenges

Build these yourself in the chapter's code, then run `python challenges.py`. Its tests fail until each challenge works, and pass when you've got it.

1. **Sliding windows:** `WindowedCount(60, slide=30)` counts each event in every 60-second window that covers it, with windows starting every 30 seconds. *Hint:* the latest window containing time `t` starts at `t - t % slide`; step back by `slide` while the start is still greater than `t - size`. Each of those windows gets the event.
2. **Session windows:** `sessions(times, gap)` groups events into bursts separated by quiet gaps longer than `gap`. *Hint:* sort the times first (a late event can bridge two sessions), then walk them, starting a new session whenever the jump from the previous time is more than `gap`.

## Go further

- Apache Flink, [Timely stream processing](https://nightlies.apache.org/flink/flink-docs-stable/docs/concepts/time/): event time, processing time, watermarks and lateness.
- Apache Flink, [Generating watermarks](https://nightlies.apache.org/flink/flink-docs-stable/docs/dev/datastream/event-time/generating_watermarks/): bounded out-of-orderness.
- Apache Flink, [Windows](https://nightlies.apache.org/flink/flink-docs-stable/docs/dev/datastream/operators/windows/): window types and allowed lateness.
- Chapter [06 · Message Queue](../06-message-queue/): the log that streams are usually read from.
