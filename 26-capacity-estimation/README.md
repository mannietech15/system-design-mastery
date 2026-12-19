# 26 · Capacity estimation

> Turn one sentence about a product into requests per second, storage and a server count, then check the rules of thumb against a simulation.

![A URL shortener estimated in five steps, from 100 million links a month to 221 workers, above a chart of measured latency rising steeply for one worker past 70% busy and staying near flat for a pool of 16](../assets/26-capacity-estimation.svg)

## The problem

Every system design interview, and every real design review, reaches the same question early: **how big is this?** "100 million new links a month" doesn't tell you whether one server is enough or whether you need a thousand. Until you turn it into requests per second and bytes, you can't choose a database, size a cache or decide whether to shard.

Nobody wants exact numbers here. They want the right order of magnitude, worked out quickly and out loud, and a design that follows from it. People use three rules of thumb to get there: round everything to one digit, use Little's Law to count servers, and keep servers about 70% busy at peak. This chapter does the arithmetic, then tests all three rules against a simulation instead of taking them on trust.

## How it works

**The arithmetic.** Start from what the product says and multiply your way to the numbers a design needs:

- **QPS** (queries per second) is the number of requests arriving each second. 100 million writes a month is 100,000,000 / 30 / 86,400, about 39 writes a second.
- The **read-to-write ratio** turns writes into reads. A link is created once and clicked often: at 100 reads per write, that's 3.9 thousand reads a second.
- The **peak factor** is how much busier the busiest hour is than the average. Traffic follows the day, so you plan for the peak, not the average. 2 is a common first guess; replace it with a measurement as soon as you have real traffic.
- **Storage** is writes per day x days kept x bytes per record.

**Rounding to one digit.** In an interview you do this aloud, so you round every input to one significant digit (3,333,333 becomes 3,000,000) and use two shortcuts: a day is about 100,000 seconds instead of 86,400, and a year is 400 days instead of 365. The errors partly cancel. Rounding the writes down 10% and the day up 16% makes writes per second 22% low. For storage, the 400-day year adds back 10%, and the result is off by 1%.

**Little's Law** connects three averages for any system that requests enter and leave:

```text
requests in flight = arrival rate x time each request spends in the system
        L          =      λ       x        W
```

At 7,716 redirects a second taking 20 ms each, 7,716 x 0.020 = 154 requests are in flight at any moment. If each **worker** (a thread, a process or a core: anything that handles one request at a time) holds one request, you need at least 154 workers just to keep up. Little proved it holds whatever the arrival pattern and whatever order requests are served in, which is why it works for back-of-the-envelope planning.

**Utilization** is the share of time the workers are busy. 154 workers for 154 requests in flight would be 100% busy, and a server at 100% has no room for a burst: every extra request waits. So you divide by a **target utilization**. At 70%, 154 / 0.7 means 221 workers.

**Why 70%?** Queueing theory gives the answer for one worker with random arrivals: the average time in the system is the work time / (1 - utilization). That's 2x at 50% busy, 10x at 90% and 20x at 95%. Latency doesn't rise in a straight line with load; it bends sharply upward near 100%. A large pool bends later, because a request only waits when every worker is busy, but it still bends. 70% keeps a margin before the bend for bursts, a slow dependency or a lost server.

## The code

All in [capacity.py](capacity.py):

- [`estimate`](capacity.py#L59-L72) is the arithmetic. With `rough=True` it rounds every input to one significant digit, with halves rounded up (2,500 becomes 3,000). It calls [`round_to_one_digit`](capacity.py#L51-L56) and uses the 100,000-second day and the 400-day year ([line 70](capacity.py#L70)), so the demo can measure how much the shortcuts cost.
- [`simulate_servers`](capacity.py#L84-L124) is a simulation: requests arrive at random times and take a random time each (exponential distributions, the textbook model for independent users), and wait first come, first served for the next free worker. A heap holds when each worker becomes free.
- The same function counts requests in flight straight from the arrival and finish events, without using Little's Law, so the demo can test the law against an independent measurement. It counts only while traffic is steady ([line 111](capacity.py#L111)): it skips the first 10% of the run, which starts empty, and stops at the last arrival, after which the queue only drains. Measured over a whole run that starts and ends empty, the law is true by arithmetic, and the test would prove nothing.
- [`workers_needed`](capacity.py#L127-L138) is Little's Law plus headroom: `ceil(peak QPS x seconds per request / target utilization)`. It rounds up, because you can't run 0.29 of a server.
- [`human`](capacity.py#L141-L154) prints numbers in the units people say aloud: 3.9 K, 3.0 TB.

## Run it

```bash
python demo.py
python -m unittest
```

The demo estimates the URL shortener from [mock interview 02](../interviews/02-url-shortener.md), then simulates its peak traffic and a range of loads with a fixed seed. Real output:

![Animated recording of python demo.py](../assets/demos/26-capacity-estimation.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: the arithmetic is exact; the request queues are simulated with a seed

[1/3] A URL shortener: 100 M new links a month, 100 reads per write, 500 bytes each,
      kept 5 years. Exact arithmetic vs rounded to one digit (a day is 100,000 s):
                                 exact   rounded   off by
      writes per second             39        30     -22%
      reads per second           3.9 K     3.0 K     -22%
      peak reads (x2)            7.7 K     6.0 K     -22%
      storage                   3.0 TB    3.0 TB      -1%

[2/3] Little's Law: at 7,716 redirects/s taking 20 ms each, how many are in flight?
      predicted (rate x time): 154.2    measured from 200,000 simulated requests: 154.3
      Workers to plan for, 70% busy at peak: 7,716 x 0.02 s / 0.7 = 221 (measured busy: 70%)

[3/3] Why 70%? Average latency, as a multiple of the work itself, as workers get busier:
      busy      1 worker   16 workers     p99, 16 workers
      50%           2.0x         1.0x                4.6x
      70%           3.2x         1.0x                4.6x
      80%           4.7x         1.1x                4.7x
      90%           9.0x         1.3x                5.0x
      95%          15.8x         1.7x                5.8x

RESULT: rounding every number to one digit changed no estimate by more than 22%.
        Little's Law predicted 154.2 requests in flight; the simulation measured 154.3.
        One worker at 95% busy made requests take 16x their work time, at 50% only 2x.
```
<!-- demo-output:end -->

What to notice:

- **Part 1: rounding costs less than you'd fear.** Every rounded number stayed within 22% of the exact one, and storage was off by 1% because two roundings cancelled. An estimate is for choosing between "one database" and "a sharded cluster", and 22% never changes that choice.
- **Part 2: Little's Law held.** Rate x time predicted 154.2 requests in flight; counting them event by event in 200,000 simulated requests measured 154.3. The 221 workers it planned ran 70% busy, as intended.
- **Part 3: latency bends, it doesn't climb.** One worker went from 2.0x its work time at 50% busy to 15.8x at 95%. A pool of 16 stayed at 1.0x up to 70% but still reached 1.7x at 95%. The p99 column (the time 99% of requests beat) starts at 4.6x even when the pool is half idle: with these random work times, some requests are simply slow. Queueing makes the tail worse on top of that.
- **Near 100%, latency is also unpredictable.** Theory says 20x at 95% busy, and the demo measured 15.8x. Three 50,000-request runs with different seeds measured 15.8x, 17.7x and 26.3x; three runs of 1,000,000 requests measured 19.6x to 21.0x. Near the bend, a short burst can double the wait.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`POOL = 64`**: compare one worker with a pool of 64 instead of 16. What does the pool's latency at 95% busy become?
   <details><summary>Answer</summary>

   <!-- predict: POOL = 16 => POOL = 64 -->
   ```text
   busy      1 worker   64 workers     p99, 64 workers
   95%          15.8x         1.1x                4.7x
   ```
   1.1x, down from 1.7x with 16. In a bigger pool, a request waits only when all 64 workers are busy at once, which is rarer at the same utilization. This is why large services can run hotter than small ones. It doesn't help the single worker: one slow database or one hot shard is still a queue of one.
   </details>

2. **`REQUEST_TIME = 0.200`**: each redirect takes 200 ms instead of 20 ms, say because the cache was removed. How many workers now?
   <details><summary>Answer</summary>

   <!-- predict: REQUEST_TIME = 0.020 => REQUEST_TIME = 0.200 -->
   ```text
   predicted (rate x time): 1,541.8    measured from 200,000 simulated requests: 1,543.3
   Workers to plan for, 70% busy at peak: 7,716 x 0.2 s / 0.7 = 2,205 (measured busy: 70%)
   ```
   2,205, ten times as many. The traffic didn't change, but each request stays in the system ten times longer, so ten times as many are in flight. Little's Law makes this the cheapest scaling lever: halving the time per request halves the servers, without changing anything about the users.
   </details>

3. **`TARGET = 0.95`**: plan for 95% busy at peak instead of 70%. How many workers, and how much slower are requests?
   <details><summary>Answer</summary>

   <!-- predict: TARGET = 0.7  => TARGET = 0.95  -->
   ```text
   predicted (rate x time): 163.2    measured from 200,000 simulated requests: 163.9
   Workers to plan for, 95% busy at peak: 7,716 x 0.02 s / 0.95 = 163 (measured busy: 95%)
   ```
   163 workers instead of 221, and requests took 163.2 / 7,716, about 21 ms on average instead of 20. A pool of 163 hides the queue well. The catch is the margin: at 95%, a burst 6% above the planned peak means more arrivals than the workers can finish, and the queue grows without limit until the burst ends. At 70%, 221 workers absorb a burst 43% above peak.
   </details>

## Trade-offs

| Choice | Lower | Higher |
|---|---|---|
| **Target utilization** | More servers, more cost; room for bursts and failures | Fewer servers; latency bends sharply near 100%, and a burst becomes a queue |
| **Peak factor** | Cheaper; fails on the busiest hour | Safer; pays for idle servers the rest of the day |
| **Precision of the estimate** | One digit, done aloud in a minute; within about 20% | Exact; slower, and no more correct, because the inputs were guesses anyway |

- **Average vs peak vs tail.** Averages size storage and bills. Peaks size servers. Tails (p99) are what users feel, and they grow faster than the average as load rises.
- **Estimating vs measuring.** An estimate tells you which design to build. Only a load test on the real system tells you where it breaks, because the first resource to run out may be memory, connections or a database lock, not CPU.
- **What this chapter leaves out:** network bandwidth (a challenge below), cache sizing, replication (each copy multiplies storage), growth over time, and burstier traffic than the random arrivals simulated here.

## How it's done in production

- **Little's Law** was proved by John Little in 1961 ("A proof for the queuing formula: L = λW", Operations Research 9(3)). His 50th-anniversary review shows that over a period that starts and ends empty the formula "is deterministic and holds exactly", that it holds when the arrival rate changes during the day, and that it "holds independent of queue discipline": first in first out, last in first out, random or by priority. He adds that the exact version describes a period already observed: "we are in the measurement business, not the forecasting business".
- **Kubernetes' HorizontalPodAutoscaler** sizes a deployment with the same arithmetic as `workers_needed`: desired replicas = ceil(current replicas x current metric value / desired metric value). Its docs give the example of a current value of 200m against a target of 100m, which doubles the replicas. It skips changes within a tolerance (0.1 by default), and its scale-down stabilization window defaults to 5 minutes, so a short dip doesn't remove servers that the next spike will need.
- **Google's SRE book** lists the mandatory steps of capacity planning: a demand forecast that "extends beyond the lead time required for acquiring capacity", including inorganic demand such as launches, and regular load testing to connect raw capacity (servers, disks) to the load the service can actually handle. Its chapter on cascading failures puts "Load test the server's capacity limits, and test the failure mode for overload" first in its list for preventing overload, and notes that "Queued requests consume memory and increase latency."

## Interview angle

1. "Estimate the load for this system." State the assumptions first (users, actions per user per day, read-to-write ratio, record size, retention), then go from daily to per second with a 100,000-second day, then apply a peak factor. *Likely follow-up:* where does the peak factor come from? From traffic graphs of a similar product; without them, 2 to 3 is a common guess, said aloud as a guess.
2. "Why design for peak and not average?" Servers that handle the average fail every day at the busiest hour. *Likely follow-up:* isn't that wasteful? Autoscaling reduces the waste, but it reacts in minutes, so the baseline still covers the fastest spike.
3. "How many servers do you need?" Little's Law: requests in flight = rate x time per request, then divide by a target utilization and by the requests one server handles at once. 7,716 a second at 20 ms is 154 in flight, 221 workers at 70%. *Likely follow-up:* what if most of the 20 ms is waiting on a database? The requests are still in flight, so they still need a slot: a thread, a connection or memory in an event loop. Asynchronous servers make a slot cheap; they don't make it free.
4. "Why not run servers at 95% to save money?" Latency bends: one worker was 2.0x its work time at 50% busy and 15.8x at 95%, and near 100% it's unpredictable too. *Likely follow-up:* do big pools need as much margin? Less: 64 workers at 95% measured 1.1x. But the margin also covers losing a server and bursts above the forecast.
5. "How much storage for 5 years?" 3.3 million links a day x 1,825 days x 500 bytes is about 3 TB. *Likely follow-up:* what changes it? Replication (3 copies is about 9 TB), indexes, and growth: a forecast should extend past the time it takes to buy capacity.
6. "Aren't your rounded numbers wrong?" Within 22% in this chapter's demo, and the errors partly cancelled. *Likely follow-up:* when would rounding mislead you? Near a threshold: if the estimate lands close to what one machine can do, work it out more carefully before deciding not to shard.
7. "How would you check the estimate?" Load test the real system until it breaks, and find out which resource runs out first. *Likely follow-up:* what do you do with the result? Turn it into a capacity per server and watch production against it, alerting well before the limit.
8. "How much memory for a cache?" A common rule of thumb: cache the 20% of daily requests that are hottest. 333 million reads a day x 20% x 500 bytes is about 33 GB, which fits in one large cache server. *Likely follow-up:* how do you know the 20% is right? Measure the hit rate once it runs; [chapter 20](../20-caching-strategies/) measures how much the caching strategy alone changes it.

## Red flags

- **Sizing for the average.** It works until the busiest hour of the first day.
- **Planning servers to run at 100%.** The math says "enough"; the queue says otherwise.
- **Six-digit precision on guessed inputs.** 38.58 writes a second from "about 100 million a month" is false precision; say 40.
- **Estimating without stating assumptions.** An interviewer can't follow or correct numbers that came from nowhere.

## Challenges

Build these yourself in the chapter's code, then run `python challenges.py`. Its tests fail until each challenge works, and pass when you've got it.

1. **Bandwidth:** add `peak_bandwidth(assume)`, the bytes per second the servers send at peak if every read returns one record. For the shortener that's about 3.9 MB/s. *Hint:* everything you need is already in `estimate`'s result and the assumptions.
2. **Little's Law, backwards:** add `max_qps(workers, seconds_per_request, target_utilization=0.7)`, the most traffic a pool can take at its target. It must agree with `workers_needed` in both directions. *Hint:* solve `workers = qps x seconds / target` for `qps`, and validate the inputs the same way `workers_needed` does.

## Go further

- John D. C. Little, [Little's Law as Viewed on Its 50th Anniversary](https://doi.org/10.1287/opre.1110.0940), Operations Research 59(3), 2011: the proof, what it doesn't assume, and how it's used in practice.
- Kubernetes, [Horizontal Pod Autoscaling](https://kubernetes.io/docs/concepts/workloads/autoscaling/horizontal-pod-autoscale/): the replica formula, tolerance and stabilization window.
- Google, Site Reliability Engineering, [Introduction](https://sre.google/sre-book/introduction/): demand forecasting and capacity planning.
- Google, Site Reliability Engineering, [Addressing Cascading Failures](https://sre.google/sre-book/addressing-cascading-failures/): overload, queues and load testing.
