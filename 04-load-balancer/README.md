# 04 · Load Balancer

> Spread requests across servers, steer around slow ones, and stop sending traffic to dead ones.

![Load balancer with health checks and a failure timeline](../assets/04-load-balancer.svg)

## The problem

One server handles 1,000 requests a second and you're getting 3,000. So you run three identical servers, called **backends**. Now every request needs to go to exactly one of them, and two things will eventually happen: one backend gets slow (a long garbage-collection pause, a noisy neighbour, a bad disk), and one dies.

A **load balancer** sits in front of the backends and makes that decision for every request. It has two jobs: *spread* the work well, and *notice* when a backend can't take any.

## How it works

**Picking a backend.** This chapter implements three strategies:

- **Round robin**: take turns, a b c a b c. It's simple and fair *if* every backend and every request is the same, and it knows nothing about how busy anyone is.
- **Least connections**: send to the backend with the fewest **active connections** (requests started but not finished). When several backends are tied, take turns among them. A slow backend finishes slowly, so its count stays high and it gets less new work. It adapts to speed without ever measuring speed.
- **Smooth weighted round robin**: give a bigger machine a bigger **weight**. With weights 5:1:1, a naive version sends a a a a a b c, five in a row to one server. The smooth version interleaves: a a b a c a a. Each round, every backend adds its weight to a running score, the highest score wins, and the winner subtracts the total of all weights.

**Noticing failures.** The balancer sends each backend a small probe on a timer, called a **health check**. A single failed probe could be a blip, so a backend is marked down only after a run of failures in a row (the **unhealthy threshold**), and marked up again only after a run of passes (the **healthy threshold**).

That creates a gap that no design can avoid. Between the moment a backend dies and the moment the checks agree it's dead, the balancer keeps sending it requests. The demo measures that **detection window**.

## The code

All in [load_balancer.py](load_balancer.py):

- Each strategy is a small class with one method, `choose(backends)`. The `Strategy` protocol lets the `LoadBalancer` take any of them.
- [`RoundRobin.choose`](load_balancer.py#L52-L57), [`LeastConnections.choose`](load_balancer.py#L71-L79) (lowest `active / weight`, then longest since last picked) and [`SmoothWeightedRoundRobin.choose`](load_balancer.py#L89-L95).
- [`LoadBalancer.acquire`](load_balancer.py#L118-L126) passes *only healthy* backends to the strategy. If none are healthy it raises instead of guessing.
- [`report_health_check`](load_balancer.py#L134-L145): streak counters, where a pass resets the failure streak and vice versa, so one success between failures keeps a backend in.

## Run it

```bash
python demo.py
python -m unittest
```

The demo is a simulation: the backends are objects in memory, time is a tick counter, and "slow" and "dead" are simulated. Real output:

![Animated recording of python demo.py](../assets/demos/04-load-balancer.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: 3 backends behind one load balancer, time in ticks

[1/3] Weights a=5, b=1, c=1 with smooth weighted round robin
      first 7 picks: a a b a c a a
      after 70 picks: a=50 b=10 c=10; longest run of one server: 4

[2/3] Server c is 5x slower than a and b. 450 requests:
      strategy             sent to c  peak in flight on c  avg time
      round robin                33%                   10    4.67 t
      least connections          10%                    3    2.80 t

[3/3] 3 requests per tick. c dies at tick 4, recovers at tick 12.
      Health checks every 2 ticks; 2 failures to mark down, 2 passes to mark up.
      tick  01234567890123456789
      a     11111121212121111111
      b     11111112121212111111
      c     1111xx........111111
      (digit = requests served, x = sent to a dead server, . = none)

RESULT: least connections cut average request time from 4.67 to 2.80 ticks,
        by sending less work to the slow server.
        c died at tick 4 but was marked down at tick 6: 2 requests hit it in between.
        It recovered at tick 12 and got traffic again from tick 14.
```
<!-- demo-output:end -->

What each part shows:

1. **Smooth weighting** keeps the exact 5:1:1 ratio (50/10/10). Notice the longest run is 4, not 2: each cycle *ends* `a a` and the next *starts* `a a`. Interleaving within a cycle doesn't fully prevent runs across cycles, which is the kind of detail to check before you promise "never more than two in a row".
2. **The slow server.** Round robin sends c a third of the traffic no matter what, so requests pile up there: 10 in flight at once. Least connections sends it 10% and cuts average request time from 4.67 to 2.80 ticks. Neither strategy measured speed; least connections just noticed c wasn't finishing.
3. **The detection window.** c died at tick 4. The checks at ticks 4 and 6 both failed, so it was marked down at 6, and the 2 requests sent in between failed. When c recovered at tick 12, it took two passing checks (ticks 12 and 14) before it got traffic again. Faster checks shrink the window but cost more probes, and a lower threshold reacts to blips.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`SERVICE_TICKS = {"a": 2, "b": 2, "c": 2}`**: nobody is slow now. How much does least connections beat round robin by?
   <details><summary>Answer</summary>

   <!-- predict: SERVICE_TICKS = {"a": 2, "b": 2, "c": 10} => SERVICE_TICKS = {"a": 2, "b": 2, "c": 2} -->
   ```text
   round robin                33%                    2    2.00 t
   least connections          33%                    2    2.00 t
   ```
   Not at all: identical results. With identical servers and identical requests, "fewest in flight" and "take turns" make the same choices. Least connections only earns its extra bookkeeping when backends differ, in speed, in hardware or in how expensive their current requests are. In production they almost always do.
   </details>

2. **`SERVICE_TICKS = {"a": 2, "b": 2, "c": 30}`**: c becomes 15 times slower instead of 5. What happens to round robin's average time?
   <details><summary>Answer</summary>

   <!-- predict: SERVICE_TICKS = {"a": 2, "b": 2, "c": 10} => SERVICE_TICKS = {"a": 2, "b": 2, "c": 30} -->
   ```text
   round robin                33%                   30   11.33 t
   least connections           3%                    3    2.93 t
   ```
   Round robin's average jumps from 4.67 to 11.33 ticks: it keeps sending a third of all traffic to c, and every one of those requests takes 30 ticks, with up to 30 of them piled up on c at once. Least connections notices c's requests aren't finishing and sends it only 3% of the traffic, so its average barely moves. One slow server can ruin the average for everyone, unless the balancer reacts to load.
   </details>

## Trade-offs

| | Round robin | Least connections | Smooth weighted RR |
|---|---|---|---|
| State needed | A counter | In-flight count per backend | A score per backend |
| Handles a slow backend | No | Yes | No |
| Handles mixed machine sizes | No | Yes, with weights | Yes |
| Works across many balancers | Yes: no shared state | Partly: each balancer only sees its own connections | Yes |

- **Active vs. passive health checks.** *Active* checks send probes on a timer, as in this chapter. *Passive* checks watch real traffic and mark a backend down after real requests fail. Passive checks react to what users actually see, but only once users have hit the failures.
- **Retrying on another backend** can hide the detection window from users, but only for requests that are safe to repeat. Retrying a `POST /payments` because the first backend timed out can charge twice. See chapter 13 on idempotency keys.
- **L4 vs. L7.** A layer 4 balancer routes TCP connections and never reads the request; it's fast and works for any protocol. A layer 7 balancer reads HTTP, so it can route by path or header, retry, and terminate TLS, at the cost of more work per request.
- **What this chapter leaves out:** sticky sessions (always sending one user to the same backend), slow start (ramping traffic up gradually on a backend that just came back), and running several balancers for redundancy.

## How it's done in production

- **Nginx** (open source): by default, requests are spread using weighted round robin, and each server's `weight` defaults to 1. `least_conn` picks the server with the fewest active connections, taking weights into account. Its built-in failure handling is *passive*: `max_fails` (default 1) failed attempts within `fail_timeout` (default 10 seconds) mark a server unavailable for that period. Periodic active health checks are part of the commercial subscription.
- **AWS Application Load Balancer** health-checks each target every `HealthCheckIntervalSeconds` (default 30 for instance and IP targets). It marks a target unhealthy after `UnhealthyThresholdCount` consecutive failures (default 2) and healthy after `HealthyThresholdCount` consecutive passes (default 5). Do the math the demo does: with defaults, a target that dies can keep receiving traffic for up to about a minute, and a recovered one waits about two and a half minutes before it gets traffic again.

## Interview angle

1. "How does a load balancer detect a dead server?" Health checks: probes on a timer, plus thresholds so one blip doesn't flap the server out. Also passive detection from real failures. *Likely follow-up:* what happens to requests during the detection window? They fail, unless the balancer retries them elsewhere, which is only safe for idempotent requests.
2. "Round robin or least connections?" Round robin when requests and servers are uniform. Least connections when request cost varies, or a server can get slow. *Likely follow-up:* the catch with least connections across many balancers is that each one only counts its own connections.
3. "Sticky sessions: when and why?" Use them when a server keeps per-user state in memory, such as a WebSocket or an old-style session. The cost is uneven load and lost state when that server dies. Prefer stateless servers with shared session storage. *Likely follow-up:* how does a balancer make sessions sticky? Usually with a cookie that names the backend, or a hash of the client's IP. Both break when the set of backends changes, so keep shared session storage anyway.
4. "Your health check endpoint returns 200, but users get errors. Why?" The check is too shallow; it proves the process is up, not that its database connection works. Make the check exercise critical dependencies, but carefully: if every backend checks the same database and it blips, every backend is marked down at once. *Likely follow-up:* so how deep should the check go? Check what this backend alone can fix (its process, disk, connection pool), and report shared dependencies separately, so one database blip doesn't empty the whole pool.
5. "A backend just came back. Should it get its full share of traffic immediately?" Usually not. Its caches are cold. Ramp it up gradually (slow start), or least connections will do some of that naturally. *Likely follow-up:* how long should the ramp be? Long enough for its caches and connection pools to warm. Measure how long its latency and error rate take to settle after a restart, and set the ramp a little longer.
6. "The load balancer is now a single point of failure. How do you fix that?" Run at least two. Either active-passive with a floating IP address that moves to the standby when the primary dies, or active-active, with several balancers behind DNS or a cloud load balancer. *Likely follow-up:* why is DNS-based failover slow? Clients and resolvers cache DNS answers for the record's TTL, and some ignore short TTLs.
7. "A new backend joins. How does least connections treat it?" It has zero connections, so it wins every pick while it has strictly fewer connections than its peers. A cold server with empty caches suddenly takes a burst of traffic, which is exactly when it is slowest. That is why balancers offer slow start, ramping a new server's weight up over a period of time. *Likely follow-up:* does round robin have the same problem? No: round robin gives a new server only its normal share from the first request. That's gentler on a cold cache, but it also ignores whether the server is slow.
8. "What is the 'power of two random choices'?" Pick two backends at random and send the request to the one with fewer connections. It gets close to least-connections balance without scanning every backend. It also avoids a herd problem: when several balancers each see the same "least loaded" server, they all pick it at once, while random pairs spread the picks out. *Likely follow-up:* why not just pick one backend at random? One random pick ignores load entirely, so a slow server keeps getting its full share. Comparing two is enough to steer away from it most of the time.

## Red flags

What makes an interviewer mark you down on this topic:

- A single load balancer with no redundancy.
- Health checks with no threshold, so one blip takes a server out.
- Ignoring the requests lost between a server dying and being marked down.
- Retrying non-idempotent requests on another backend.

## Challenges

Build these yourself in the chapter's code, then run `python challenges.py`. Its tests fail until each challenge works, and pass when you've got it.

1. **Power of two random choices:** pick two backends at random, send to the less busy one. *Hint:* `rng.sample(backends, 2)`, then compare `active / weight`.
2. **Passive health checks:** mark a backend down after real requests fail in a row. *Hint:* reuse the `failed_checks` streak counter, but never mark a backend healthy here.

## Go further

- Nginx, [ngx_http_upstream_module](https://nginx.org/en/docs/http/ngx_http_upstream_module.html): round robin, `least_conn`, `weight`, `max_fails`, `fail_timeout`.
- AWS, [Health checks for Application Load Balancer target groups](https://docs.aws.amazon.com/elasticloadbalancing/latest/application/target-group-health-checks.html): intervals and thresholds with defaults.
