# 24 · Distributed Tracing

> Follow one request through every service it touches, see where its time went, and keep the traces that matter without storing them all.

![A request fanning out across services with a traceparent header, and its waterfall with the critical path](../assets/24-distributed-tracing.svg)

## The problem

A user clicks "checkout" and waits 2 seconds. The click went to a frontend, which called auth, cart, recommendations, pricing and payment, and cart called a database. Each service has its own logs and its own latency graph, and each one looks fine on its own. Nobody can see the request as one thing.

You need three answers. Which services did this request touch, in what order? Which of them did the request actually **wait** on? And since recording every request across every service is expensive, which requests do you keep?

## How it works

**Spans and traces.** Each service records a **span** for its work: service name, start, end, and whether it failed. Every span of one request carries the same **trace ID**. Each span also has its own **span ID**, and stores the ID of the span that called it, its **parent**. Group spans by trace ID and follow the parent links, and you get the request's whole tree.

**Propagation.** The trace ID has to travel with the request. When a service calls another, it adds a header. The W3C standard header is **traceparent**:

```text
traceparent: 00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01
             version  trace ID (32 hex)        parent span ID  flags
```

The receiver reads it, creates its own span with that trace ID, and records the caller's span ID as its parent. If any service in the chain fails to forward the header, everything below it starts a new, disconnected trace.

**The critical path.** In a waterfall view, spans overlap: some calls run in parallel. The **critical path** is the chain of spans the request actually waited on. Walk backwards from the end of a span: the child that finished last is what it waited on last. Before that child started, it waited on whichever child finished last before that moment, and so on. Speeding up a span on the critical path speeds up the request. Speeding up a span off it saves nothing.

**Sampling.** Recording every span of every request costs network, storage and money. **Head sampling** decides at the first service, say "keep 10%", and puts the decision in the header's sampled flag so every other service obeys it. It's cheap, but it decides before anyone knows whether the request will fail. **Tail sampling** records everything, waits until a trace is complete, then decides: keep every error, every slow request, and a small sample of normal ones. It keeps exactly what you want, at the cost of buffering every span until the decision.

## The code

All in [tracing.py](tracing.py):

- [`format_traceparent` and `parse_traceparent`](tracing.py#L44-L56): build and read the header. A malformed header returns `None`, so the receiver starts a new trace instead of crashing.
- [`Tracer.start`](tracing.py#L90-L97): with no parent, start a new trace and make the head-sampling decision ([line 93](tracing.py#L93)); with one, keep its trace ID and its decision ([line 96](tracing.py#L96)).
- [`Tracer.finish`](tracing.py#L99-L105): only sampled spans are kept ([line 104](tracing.py#L104)).
- [`critical_path`](tracing.py#L115-L131): the backwards walk. The root is the one span with no parent in the recorded trace, even if an external caller sent a `traceparent` header. [`_waited_on`](tracing.py#L134-L141) picks the child that finished last before the cursor ([line 138](tracing.py#L138)) and moves the cursor to that child's start ([line 140](tracing.py#L140)).
- [`TailSampler.keep`](tracing.py#L156-L162): errors and slow traces always, a fraction of the rest.

## Run it

```bash
python demo.py
python -m unittest
```

The demo is a simulation: no real network. Each service is a function that "works" for a random, seeded time, then calls its downstream services, passing a real `traceparent` header. Times are simulated milliseconds. Real output:

![Animated recording of python demo.py](../assets/demos/24-distributed-tracing.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: one checkout request fans out to 7 services; times are simulated ms

[1/4] One trace. Every span shares a trace ID, carried in a header like:
      traceparent: 00-1e2feb89414c343c1027c4d1c386bbc4-91b7584a2265b1f5-01
      span                   start  took   (* = critical path, # = 5 ms)
    * frontend                   0   160   ################################
    *   auth                    12     7     #
        cart                    19    34       #######
        pricing                 19    43       #########
    *   recommendations         19    72       ##############
          inventory-db          24    29        ######
    *   payment                 91    69                     ##############

[2/4] Make one service twice as fast. Request took 160 ms.
      pricing          (slowest span NOT on the critical path): 160 ms
      recommendations  (slowest span on the critical path):     131 ms

[3/4] The cart service forgets to forward the traceparent header
      traces recorded: 2 instead of 1
      1e2feb89...: frontend, auth, cart, recommendations, pricing, payment
      e4b06ce6...: inventory-db

[4/4] 4,000 requests. Which traces does each sampling strategy keep?
      34 requests failed and 45 took 260 ms or more.
      strategy                           traces kept  errors kept  slow kept
      head: sample 10% at the start              421        4 / 34      8 / 45
      tail: errors + slow + 5% of rest           262       34 / 34     45 / 45
      Tail sampling had to buffer all 28,000 spans to decide.

RESULT: halving pricing saved 0 ms; halving recommendations saved 29 ms.
        Head sampling kept 4 of 34 failed requests; tail sampling kept all of them.
```
<!-- demo-output:end -->

What to notice:

- **The waterfall explains the 160 ms.** The frontend waited on auth, then on recommendations (the slowest of three parallel calls), then on payment. Cart, its database and pricing finished early and didn't matter.
- **Optimizing off the critical path is wasted work.** Making pricing twice as fast changed nothing. Making recommendations twice as fast cut 29 ms, and not more, because pricing then became the slowest of the three parallel calls and took over the critical path.
- **One missing header breaks the picture.** When cart didn't forward `traceparent`, its database span landed in a separate trace with no parent. In a real tracing tool, the cart span simply looks like it called nothing.
- **Head sampling throws away what you need most.** It kept 10% of traces, so it kept roughly 10% of failures. Tail sampling kept fewer traces in total, yet every failure and every slow request, but only by buffering every span first.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`"recommendations": 30`**: a team makes recommendations three times faster. How much faster does checkout get, and what's on the critical path now?
   <details><summary>Answer</summary>

   <!-- predict: "recommendations": 90 => "recommendations": 30 -->
   ```text
   *   pricing                 19    43       #########
   [2/4] Make one service twice as fast. Request took 131 ms.
   ```
   Checkout drops from 160 to 131 ms, not by the full 48 ms recommendations saved: once it finishes before pricing, pricing becomes the slowest call in that parallel stage, and the critical path moves to it. Speeding up a step only helps until another step becomes the bottleneck. Re-read the trace after every optimization; the path you tuned may no longer be the path.
   </details>

2. **`HEAD_RATE, TAIL_EXTRA = 0.10, 0.0`**: the tail sampler keeps only errors and slow traces, no sample of normal ones.
   <details><summary>Answer</summary>

   <!-- predict: HEAD_RATE, TAIL_EXTRA = 0.10, 0.05 => HEAD_RATE, TAIL_EXTRA = 0.10, 0.0 -->
   ```text
   tail: errors + slow + 0% of rest            79       34 / 34     45 / 45
   ```
   It still keeps every error and every slow request, in 79 traces instead of 262. But now you have no normal traces at all, so you can't answer "what does a healthy checkout look like?" or compare a slow trace with a typical one. That's why tail samplers keep a small random share of ordinary traffic as a baseline.
   </details>

## Trade-offs

| Choice | Gain | Cost |
|---|---|---|
| Trace everything | Nothing missed | Network, storage and money on every request |
| Head sampling | Cheap; unsampled spans are never sent | Keeps errors only as often as the sample rate |
| Tail sampling | Keeps every error and slow trace | Must buffer all spans of a trace before deciding |
| More spans per service | Finer detail | More overhead and noise |

- **Propagation is everyone's job.** One service, queue or thread pool that drops the context breaks every trace through it. Use the standard header, and propagate through message queues too (put the context in the message).
- **Tail sampling needs a place to gather traces.** All spans of a trace must reach the same decision point, which usually means routing by trace ID to one collector, and holding spans until the trace looks complete.
- **The critical path is a simplification.** It assumes the parent waited on its latest-finishing child. With background work, retries or fire-and-forget calls, it can mislead. Read the waterfall too.
- **What this chapter leaves out:** clock skew between machines (span times from different hosts don't line up exactly), span attributes and events, `tracestate` (vendor data alongside `traceparent`), and linking traces to logs and metrics.

## How it's done in production

- **W3C Trace Context** (a W3C Recommendation, 23 November 2021) defines the header as `version-format = trace-id "-" parent-id "-" trace-flags`. The trace ID "is represented as a 16-byte array" (32 lowercase hex characters) and the parent ID "is represented as an 8-byte array". For the flags, "When set, the least significant bit (right-most), denotes that the caller may have recorded trace data."
- **OpenTelemetry** defines the two sampling styles: "Head sampling is a sampling technique used to make a sampling decision as early as possible." and "Tail sampling is where the decision to sample a trace takes place by considering all or most of the spans". It names the cost of head sampling: "you cannot ensure that all traces with an error within them are sampled with head sampling alone."
- **Google's Dapper** paper (Sigelman et al., 2010) describes a production tracing system built with design choices "such as the use of sampling and restricting the instrumentation to a rather small number of common libraries."

## Interview angle

1. "A request is slow, and every service's dashboard looks fine. How do you find out why?" Distributed tracing: propagate a trace ID, record spans, look at the waterfall and the critical path. *Likely follow-up:* how does the trace ID get from service to service? In a request header, `traceparent`, injected by each caller and extracted by each callee.
2. "What's the critical path, and why does it matter?" The chain of work the request actually waited on. Only speeding that up helps; parallel work that finishes early doesn't affect latency. *Likely follow-up:* how do you find the critical path in a trace? Walk back from the end of the root span: the child that finished last is what it waited for. Before that child started, take the one that finished last before that moment, and repeat inside each child.
3. "Head or tail sampling?" Head for cheap, uniform sampling of high-volume traffic. Tail when you must keep every error and slow trace, accepting the cost of buffering spans and routing each trace to one decision point. Many systems combine them. *Likely follow-up:* why must all of a trace's spans reach one decision point? Tail sampling decides on the whole trace, so whatever decides needs every span. Route spans by trace ID.
4. "Some traces stop at one service. What happened?" That service, or a queue or thread pool in it, isn't propagating context. Its downstream spans become separate root traces. *Likely follow-up:* how do you find the culprit? Look for root spans that start during another service's call. The service just before the break is the one dropping the context.
5. "How do you trace through a message queue?" Put the trace context in the message's metadata; the consumer starts a span with the producer's span as its parent (or as a link, if one message fans in from many). *Likely follow-up:* why a link instead of a parent? A span has one parent. A batch consumer handling many messages relates to many traces at once, which links can express.
6. "Tracing adds overhead. How do you keep it low?" Sample, keep span creation cheap, export asynchronously in batches, and instrument shared libraries (HTTP, RPC, database clients) rather than every function. *Likely follow-up:* how do you choose the sample rate? From volume and budget: enough traces that rare paths show up, which is why errors and slow traces are usually kept regardless.
7. "Why can't you just correlate logs by timestamp?" Clocks differ across machines, thousands of requests overlap in time, and parallel calls interleave. A shared ID is the only reliable join key. *Likely follow-up:* so how do logs and traces fit together? Write the trace ID into every log line, so you can jump from a slow span to exactly its logs.
8. "How would you find the slowest dependency across all traffic, not one request?" Aggregate span durations, or better, time spent on the critical path, per service across many sampled traces. Tail sampling biases this toward slow traces, so use the baseline sample for averages. *Likely follow-up:* why the critical path and not total time? A slow call that ran alongside a slower one cost the user nothing. The demo shows halving an off-path service saves 0 ms.

## Red flags

What makes an interviewer mark you down on this topic:

- Optimizing the slowest span without checking whether the request waited on it.
- Forgetting that one service not propagating context breaks every trace through it.
- Head sampling and then expecting to find every failed request.
- Proposing to trace every request at full detail with no thought about cost.

## Challenges

Build these yourself in the chapter's code, then run `python challenges.py`. Its tests fail until each challenge works, and pass when you've got it.

1. **Self time:** `self_time(trace)` returns, for each span, the time it spent not waiting on any child. *Hint:* sort the children's `(start, end)` intervals, merge overlapping ones (like merging meeting times), and subtract the merged total from the span's duration.
2. **Sampling from the trace ID:** `should_sample(trace_id, rate)` decides from the trace ID alone, so every service agrees without talking. *Hint:* trace IDs are random, so read part of the hex as an integer and compare it with `rate` times the largest value that part can hold.

## Go further

- W3C, [Trace Context](https://www.w3.org/TR/trace-context/): the `traceparent` header.
- OpenTelemetry, [Sampling](https://opentelemetry.io/docs/concepts/sampling/): head and tail sampling.
- Sigelman et al., [Dapper, a Large-Scale Distributed Systems Tracing Infrastructure](https://research.google/pubs/dapper-a-large-scale-distributed-systems-tracing-infrastructure/) (Google, 2010).
- Chapter [07 · Circuit Breaker](../07-circuit-breaker/): what to do once a trace shows a dependency is slow.
