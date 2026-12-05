"""Demo: trace a checkout request through 7 services, find the critical path, sample traces.

SIMULATION: no real network. Each service is a function that "works" for a random time drawn
from a seeded generator, then calls other services, passing a W3C traceparent header. Times are
simulated milliseconds, not measurements. Output is the same on every run.
"""

from __future__ import annotations

import random

from tracing import (Span, TailSampler, Tracer, critical_path, format_traceparent,
                     parse_traceparent, traces)

# Each service does its own work, then runs stages in order; calls inside a stage run in parallel.
TOPOLOGY = {
    "frontend": [["auth"], ["cart", "recommendations", "pricing"], ["payment"]],
    "cart": [["inventory-db"]],
}
WORK_MS = {"frontend": 6, "auth": 12, "cart": 8, "inventory-db": 18, "recommendations": 90,
           "pricing": 35, "payment": 55}
PAYMENT_FAILURE_RATE, REQUESTS, SLOW_MS = 0.01, 4_000, 260
HEAD_RATE, TAIL_EXTRA = 0.10, 0.05  # head: share sampled; tail: share of normal traces kept


def handle(tracer: Tracer, timing: random.Random, service: str, headers: dict[str, str],
           now: float, speedup: dict[str, float], broken: set[str]) -> tuple[float, bool]:
    """Run one service: returns (finish time, error). Mirrors what instrumented code does."""
    span = tracer.start(service, parse_traceparent(headers.get("traceparent")), now)
    clock = now + WORK_MS[service] * timing.lognormvariate(0, 0.3) * speedup.get(service, 1)
    error = service == "payment" and timing.random() < PAYMENT_FAILURE_RATE
    for stage in TOPOLOGY.get(service, []):
        ends = []
        for child in stage:
            # Propagation: a well-behaved service forwards the context in the outgoing request.
            out = {} if service in broken else {"traceparent": format_traceparent(span.context)}
            end, child_error = handle(tracer, timing, child, out, clock, speedup, broken)
            ends.append(end)
            error |= child_error
        clock = max(ends)  # a stage is done when its slowest parallel call is done
    tracer.finish(span, clock, error)
    return clock, error


def one_request(speedup: dict[str, float] | None = None, broken: frozenset[str] = frozenset()
                ) -> tuple[list[Span], float]:
    tracer = Tracer(random.Random(1))
    end, _ = handle(tracer, random.Random(24), "frontend", {}, 0.0, speedup or {}, set(broken))
    return tracer.spans, end


def depth(span: Span, by_id: dict[str, Span]) -> int:
    return 0 if span.parent_id not in by_id else 1 + depth(by_id[span.parent_id], by_id)


def main() -> None:
    print("SIMULATION: one checkout request fans out to 7 services; times are simulated ms")
    print()
    spans, total = one_request()
    by_id = {s.span_id: s for s in spans}
    path = critical_path(spans)
    root = path[0]
    print("[1/4] One trace. Every span shares a trace ID, carried in a header like:")
    print(f"      traceparent: {format_traceparent(root.context)}")
    print(f"      {'span':<22}{'start':>6}{'took':>6}   (* = critical path, # = 5 ms)")
    for span in sorted(spans, key=lambda s: (s.start, s.end)):
        mark = "*" if span in path else " "
        name = "  " * depth(span, by_id) + span.service
        bar = " " * round(span.start / 5) + "#" * max(1, round(span.duration / 5))
        print(f"    {mark} {name:<22}{span.start:>6.0f}{span.duration:>6.0f}   {bar}")
    print()

    off_path = max((s for s in spans if s not in path), key=lambda s: s.duration)
    on_path = max(path[1:], key=lambda s: s.duration)
    _, faster_off = one_request({off_path.service: 0.5})
    _, faster_on = one_request({on_path.service: 0.5})
    print(f"[2/4] Make one service twice as fast. Request took {total:.0f} ms.")
    print(f"      {off_path.service:<16} (slowest span NOT on the critical path): "
          f"{faster_off:.0f} ms")
    print(f"      {on_path.service:<16} (slowest span on the critical path):     "
          f"{faster_on:.0f} ms")
    print()

    broken_spans, _ = one_request(broken=frozenset({"cart"}))
    split = traces(broken_spans)
    print("[3/4] The cart service forgets to forward the traceparent header")
    print(f"      traces recorded: {len(split)} instead of 1")
    for trace_id, members in split.items():
        services = ", ".join(s.service for s in sorted(members, key=lambda s: s.start))
        print(f"      {trace_id[:8]}...: {services}")
    print()

    print(f"[4/4] {REQUESTS:,} requests. Which traces does each sampling strategy keep?")
    timing = random.Random(7)
    head, everything = Tracer(random.Random(2), HEAD_RATE), Tracer(random.Random(3), 1.0)
    errors = slow = 0
    for _ in range(REQUESTS):
        state = timing.getstate()  # replay the same request through both tracers
        end, error = handle(head, timing, "frontend", {}, 0.0, {}, set())
        timing.setstate(state)
        handle(everything, timing, "frontend", {}, 0.0, {}, set())
        errors, slow = errors + error, slow + (end >= SLOW_MS)
    tail = TailSampler(SLOW_MS, TAIL_EXTRA, random.Random(4))
    kept_head = list(traces(head.spans).values())
    kept_tail = [t for t in traces(everything.spans).values() if tail.keep(t)]
    print(f"      {errors} requests failed and {slow} took {SLOW_MS} ms or more.")
    print(f"      {'strategy':<34}{'traces kept':>12}{'errors kept':>13}{'slow kept':>11}")
    for label, kept in ((f"head: sample {HEAD_RATE:.0%} at the start", kept_head),
                        (f"tail: errors + slow + {TAIL_EXTRA:.0%} of rest", kept_tail)):
        kept_errors = sum(any(s.error for s in t) for t in kept)
        kept_slow = sum(max(s.end for s in t) >= SLOW_MS for t in kept)
        print(f"      {label:<34}{len(kept):>12,}{kept_errors:>9} / {errors}"
              f"{kept_slow:>7} / {slow}")
    print(f"      Tail sampling had to buffer all {len(everything.spans):,} spans to decide.")
    print()
    print(f"RESULT: halving {off_path.service} saved {total - faster_off:.0f} ms; halving "
          f"{on_path.service} saved {total - faster_on:.0f} ms.")
    print(f"        Head sampling kept {sum(any(s.error for s in t) for t in kept_head)} of "
          f"{errors} failed requests; tail sampling kept all of them.")


if __name__ == "__main__":
    main()
