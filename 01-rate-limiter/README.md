# 01 · Rate Limiter

> Stop one client from flooding your API, using two algorithms in ~120 lines of Python.

![Token bucket and sliding window counter](../assets/01-rate-limiter.svg)

## The problem

Your login endpoint normally gets 50 requests a second. One morning a single IP address sends 3,000 a second, maybe a buggy retry loop or someone guessing passwords. Your database slows down, and every *other* user now waits too. You need a gatekeeper that says "this client has had enough for now" before the request reaches anything expensive.

That gatekeeper is a **rate limiter**: for every incoming request, it decides *allow* or *reject*, so that no client sends more than a fixed number of requests per unit of time. A rejected request gets HTTP status **429 Too Many Requests**.

## How it works

Both algorithms answer the same question, "has this client gone over its limit?", in different ways.

The token bucket (left of the diagram). Picture a bucket that holds at most 10 tokens. Every request takes one token out. Tokens drip back in at a steady rate, say 10 per second. If the bucket is empty, the request is rejected.
- The **capacity** is the biggest **burst** (many requests at almost the same moment) you accept.
- The **refill rate** is the average rate you accept over the long run.

The sliding window counter (right of the diagram). The goal is "at most 10 requests in *any* 1-second span." Storing every request's timestamp would answer this exactly but costs memory per request. Instead, the algorithm keeps only two numbers: the count for the current fixed **window** (a time span such as 1.0 s to 2.0 s) and the count for the previous one. It then *estimates*:

```
estimate = previous_count x (share of the previous window still inside the last 1 s) + current_count
```

In the diagram, it's 1.3 s, so the last second still overlaps 70% of the previous window: `10 x 0.7 + 3 = 10`. One more request would make 11, so it's rejected. The estimate assumes the previous window's requests were spread evenly. That assumption is the price for using only two counters.

Why not just a **fixed window** ("reset the counter every second")? A client can send 10 requests at 0.99 s and 10 more at 1.01 s: that's 20 in 0.02 s, and both windows look fine. The sliding window counter catches this; there's a test proving it (`test_a_burst_at_a_window_boundary_does_not_double_the_limit`).

## The code

All in [rate_limiter.py](rate_limiter.py):

- [`TokenBucket._refill`](rate_limiter.py#L44-L51): there's no background timer adding tokens. Each time a request arrives, the bucket calculates `elapsed time x refill_rate` and adds that many tokens at once. It gives the same result as a timer, without a thread. The `min(...)` on [line 50](rate_limiter.py#L50) stops an idle client from saving up an unlimited burst.
- [`TokenBucket.retry_after`](rate_limiter.py#L61-L69): when a request is rejected, tells the client how long until the next token arrives. A server sends this number in the `Retry-After` header.
- [`SlidingWindowCounter._advance`](rate_limiter.py#L97-L105): when time moves into a new window, the current count becomes the previous count. If a whole window passed in silence, the previous count is 0.
- [`SlidingWindowCounter.estimated_count`](rate_limiter.py#L107-L116): the weighted formula from the diagram.

Both classes take a `clock` argument, a function that returns the current time. Real code uses the default `time.monotonic`, a clock that never jumps backwards when the system time changes. The demo and tests pass in a *simulated* clock instead, so they run instantly and give the same result on every run.

## Run it

```bash
python demo.py
python -m unittest
```

The demo is a simulation: no network or server, just 100 request timestamps sent through both limiters on a simulated clock. Real output:

![Animated recording of python demo.py](../assets/demos/01-rate-limiter.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: 1 client, 100 requests in 5 s, limit = 10 requests/second
[1/3] Traffic: a burst of 30 requests at t=0, then 70 spread over 0.5-5.0 s.
[2/3] Sending every request through both limiters (same timestamps for both)...

time (s)      sent    token bucket    sliding window
----------------------------------------------------
0.0-0.5         30              10                10
0.5-1.0         11               9                 0
1.0-1.5          7               5                 4
1.5-2.0         10               5                 5
2.0-2.5          7               4                 3
2.5-3.0          4               4                 4
3.0-3.5         11               7                 5
3.5-4.0          8               5                 4
4.0-4.5          7               4                 4
4.5-5.0          5               5                 5
----------------------------------------------------
total          100              58                44

[3/3] What the numbers mean:
  Ceiling over 5 s: token bucket 60 (starts full: 10 burst + 50), sliding window ~50
  First rejected request was told: Retry-After 0.10 s

RESULT: the burst of 30 was cut to 10 (bucket) and 10 (window).
        Right after it, the bucket allowed 9 more in 0.5-1.0 s; the window allowed 0.
        A token bucket forgives a burst quickly; a sliding window remembers it.
```
<!-- demo-output:end -->

Look at the `0.5-1.0` row. Both algorithms let 10 requests through the burst at `t=0`. Right after it, the token bucket has already refilled and allows 9 more, but the sliding window allows 0, because those 10 burst requests are still "inside the last second." Neither is wrong; they're different policies. That difference is what the trade-offs below are about.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`LIMIT_PER_SECOND = 30`**: the burst is now exactly the limit. Does either limiter reject anything?
   <details><summary>Answer</summary>

   <!-- predict: LIMIT_PER_SECOND = 10 => LIMIT_PER_SECOND = 30 -->
   ```text
   0.5-1.0         11              11                 0
   total          100             100                89
   ```
   The token bucket rejects nothing. The sliding window rejects all 11 requests between 0.5 and 1.0 s, because 30 + 11 = 41 requests fall inside one rolling second. So which one enforced "30 per second"? The window did. A token bucket limits the *average* rate: a full bucket plus a second of refill let 41 through in under a second. That's a feature if you want to forgive bursts, and a surprise if your contract says "never more than 30 in any second".
   </details>

2. **`LIMIT_PER_SECOND = 5`**: halve the limit. Does the token bucket's total halve too, from 58?
   <details><summary>Answer</summary>

   <!-- predict: LIMIT_PER_SECOND = 10 => LIMIT_PER_SECOND = 5 -->
   ```text
   total          100              29                21
   ```
   Exactly: 29. While the client sends more than the limit, a token bucket's total is set by the limit alone: 5 for the starting burst plus 5 a second after that, minus the moments the client sent nothing. The traffic didn't change, so the bucket's ceiling (30 over 5 seconds) is what you see.
   </details>

## Trade-offs

| | Token bucket | Sliding window counter | Fixed window | Sliding window log |
|---|---|---|---|---|
| Memory per client | 2 numbers | 3 numbers | 2 numbers | 1 timestamp per request |
| Allows bursts? | Yes, up to capacity, by design | No more than the limit in a window | Up to 2x the limit at window edges | No |
| Accuracy | Exact for its rule | Approximate (assumes even spread) | Exact per window, leaky at edges | Exact |
| Easy to explain to API users? | "10/s, bursts of 10" | "10 per rolling second" | "10 per calendar second" | "10 per rolling second" |

- Choose a token bucket when short bursts are normal and fine, like a mobile app syncing several things at launch.
- Choose a sliding window counter when you want a strict-feeling "N per window" at very low memory cost.
- A **sliding window log** (store every timestamp) is exact but uses memory per request.
- A **leaky bucket** queues requests and processes them at a fixed rate, smoothing output instead of rejecting bursts.

What this chapter leaves out: it limits one client in one process. Real limiters keep one limiter per key (API key, user ID, or IP address), and they must share state across many servers. Otherwise each of 50 servers allows the full limit, and the client gets 50 times the limit.

## How it's done in production

- Stripe wrote in 2017 that it runs four kinds of limiters in production: a request rate limiter, a concurrent requests limiter, and two load shedders (which drop low-priority traffic when the system is overloaded). The same post says it uses the token bucket algorithm and implements its limiters with Redis.
- AWS API Gateway throttles with a token bucket. Its *rate* setting is the refill rate (tokens per second) and its *burst* setting is the bucket's capacity. Over the limit, clients get 429.
- Cloudflare described in 2017 the same sliding window approximation as this chapter (`previous x overlap + current`). In their analysis of 400 million requests, 0.003% were wrongly allowed or rate-limited.
- Nginx's `limit_req` module limits requests using the leaky bucket method.
- To share state across servers, a common approach is to keep the counters in Redis, an in-memory data store all your servers can reach. Redis runs a Lua script atomically: no other command runs while the script executes. That lets "read the counter, decide, update the counter" happen as one step, so two servers can't both spend the last token.
- To tell clients to back off, servers use HTTP status `429 Too Many Requests` (RFC 6585) may include a `Retry-After` header (RFC 9110). Its value is either a date or a number of seconds to wait, which is what `retry_after()` computes.

## Interview angle

1. "Design a rate limiter for a public API." Ask first: limit per user, per API key, or per IP? Are bursts OK? Pick token bucket vs. sliding window from the answers. Store state in a shared, fast store (Redis) and return 429 + `Retry-After`. *Likely follow-up:* where does the limiter live: API gateway, middleware, or each service?
2. "How do you rate-limit across 50 servers?" If each server keeps its own counters, the client gets 50x the limit. Centralise the counters (Redis + an atomic script) or use a gateway in front. *Likely follow-up:* what if Redis is down? Decide whether to **fail open** (allow everything) or **fail closed** (reject everything), and say why.
3. "Token bucket or sliding window?" If bursts are acceptable, use a token bucket. For a strict rolling limit at low memory cost, use a sliding window counter. If you need exact counts and traffic is low, use a sliding window log. *Likely follow-up:* can you use both? Yes: a token bucket for short bursts plus a sliding window over a longer period, such as a day, and a request must pass both.
4. "What's wrong with a fixed window?" It lets 2x the limit through at a window boundary. Explain the 0.99 s / 1.01 s example. *Likely follow-up:* when is a fixed window still fine? For coarse limits such as a daily quota, where a brief double burst at the boundary does no harm. It's the cheapest option: one counter per key.
5. "How should a client react to a 429?" Wait for `Retry-After`, then retry with exponential backoff plus random jitter, so that thousands of clients don't all retry at the same instant. *Likely follow-up:* what if a client ignores `Retry-After`? The server keeps refusing it cheaply, since the limiter runs before any real work. Repeat offenders can get a longer block or a lower limit.
6. "How do you implement a token bucket in Redis without race conditions?" Keep `tokens` and `last_refill` in one hash per client and do the refill-and-take inside a single Lua script, so no other command can run between the read and the write. Give the key a TTL so idle clients don't use memory forever. *Likely follow-up:* whose clock do you use? If each app server passes its own time, clock skew between servers lets a client gain or lose tokens. Reading the time inside the script avoids that.
7. "You need a global limit of 1,000 requests a second across three regions. How?" Checking one central counter on every request adds a cross-region round trip to every call. Usually each region gets a share of the budget (say 333) and enforces it locally, and the shares are adjusted every few seconds based on observed demand. You accept a brief overshoot in exchange for latency. *Likely follow-up:* what if one region gets most of the traffic? Rebalance the shares, or let regions borrow unused budget.
8. "What should the limiter key be for users who aren't logged in?" The IP address is a weak key. Many users can share one IP behind a corporate or mobile carrier NAT, and one IPv6 user can control a whole /64 range, so limit IPv6 by prefix. Combine per-IP limits with per-account limits after login, and charge expensive endpoints (login, search) more tokens than cheap ones. *Likely follow-up:* how do you stop someone creating many accounts to get more quota? Rate-limit account creation itself and make it cost something (email or phone verification), and keep a per-IP or per-prefix limit underneath the per-account one.

## Red flags

What makes an interviewer mark you down on this topic:

- Keeping counters in each server's memory, so 50 servers allow 50 times the limit.
- "Read the count, then increment it" with no atomicity across servers.
- Picking an algorithm without asking whether bursts are acceptable.
- No plan for when the limiter's store is down (fail open or fail closed?).

## Challenges

Build these yourself in the chapter's code, then run `python challenges.py`. Its tests fail until each challenge works, and pass when you've got it.

1. **Weighted requests:** give `allow` a `cost` so a search can spend 5 tokens and a status check 1. *Hint:* compare `self._tokens >= cost`, and check `cost` against `capacity` before anything else.
2. **The fixed window, and its flaw:** build `FixedWindowCounter` and watch it let 20 requests through in 0.02 s. *Hint:* keep the current window number, `int(now // window_seconds)`, and reset the count when it changes.

## Go further

- Stripe, [Scaling your API with rate limiters](https://stripe.com/blog/rate-limiters) (2017): token bucket, Redis, the four limiter types.
- Cloudflare, [How we built rate limiting capable of scaling to millions of domains](https://blog.cloudflare.com/counting-things-a-lot-of-different-things/) (2017): the sliding window approximation and its measured error.
- AWS, [Throttle requests to your REST APIs](https://docs.aws.amazon.com/apigateway/latest/developerguide/api-gateway-request-throttling.html): token bucket rate and burst.
- Nginx, [ngx_http_limit_req_module](https://nginx.org/en/docs/http/ngx_http_limit_req_module.html): leaky bucket limiting.
- Redis, [Scripting with Lua](https://redis.io/docs/latest/develop/programmability/eval-intro/): atomic script execution.
- [RFC 6585 §4](https://www.rfc-editor.org/rfc/rfc6585#section-4): `429 Too Many Requests`. [RFC 9110 §10.2.3](https://www.rfc-editor.org/rfc/rfc9110#section-10.2.3): `Retry-After`.
- [Throt](https://github.com/mannietech15/throt): a fuller rate-limiting engine by this repo's author.
