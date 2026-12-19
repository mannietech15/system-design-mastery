"""A load balancer: three ways to pick a server, plus health checks that take dead ones out.

A *load balancer* sits in front of several identical servers (*backends*) and sends each
incoming request to one of them, so no single server is overwhelmed and one can fail without
taking the whole service down.

Reading order:
    1. Backend                   - one server, and what the balancer tracks about it.
    2. RoundRobin                - take turns.
    3. LeastConnections          - send to whoever is least busy right now.
    4. SmoothWeightedRoundRobin  - take turns, but bigger servers get more turns, spread out.
    5. LoadBalancer              - applies a strategy to the healthy backends only.

Terms used below:
    active connections - requests a backend has started but not finished yet.
    health check       - a small probe request ("are you alive?") sent on a timer.
    threshold          - how many checks in a row must fail (or pass) before the balancer
                         believes it. One failed check might just be a blip.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass
class Backend:
    name: str
    weight: int = 1
    healthy: bool = True
    active: int = 0
    current_weight: int = 0  # running score, used only by SmoothWeightedRoundRobin
    failed_checks: int = 0  # consecutive
    passed_checks: int = 0  # consecutive

    def __post_init__(self) -> None:
        if not isinstance(self.weight, int) or isinstance(self.weight, bool) or self.weight < 1:
            raise ValueError(f"{self.name}: weight must be an int >= 1, got {self.weight!r}")


class Strategy(Protocol):
    def choose(self, backends: list[Backend]) -> Backend: ...


class RoundRobin:
    """1, 2, 3, 1, 2, 3... Ignores how busy each backend is."""

    def __init__(self) -> None:
        self._turn = 0

    def choose(self, backends: list[Backend]) -> Backend:
        # When a backend drops out the list gets shorter and the rotation shifts a little.
        # Harmless: every healthy backend still gets an equal share over time.
        backend = backends[self._turn % len(backends)]
        self._turn += 1
        return backend


class LeastConnections:
    """Pick the backend with the fewest requests in flight, relative to its weight.

    A slow backend finishes requests slowly, so its count stays high and it gets fewer new
    ones. It adapts to speed without ever measuring speed.

    Ties go round in turns, like the nginx least_conn method: if every backend is idle each
    time a request arrives, min() would always pick the first and the rest get nothing.
    """

    def __init__(self) -> None:
        self._next = 0  # where the next search for a least-busy backend starts

    def choose(self, backends: list[Backend]) -> Backend:
        count = len(backends)
        start = self._next % count
        best = min(range(count), key=lambda i: backends[i].active / backends[i].weight)
        least = backends[best].active / backends[best].weight
        # Walk from where we stopped: the first backend whose load equals the minimum wins,
        # so equally busy backends take turns instead of the first one taking everything.
        for step in range(count):
            index = (start + step) % count
            if backends[index].active / backends[index].weight == least:
                best = index
                break
        self._next = best + 1
        return backends[best]



class SmoothWeightedRoundRobin:
    """Weights 5:1:1 give a 5:1:1 split, interleaved (a a b a c a a), not in bursts (aaaaabc).

    Each round every backend adds its weight to a running score. The highest score wins and
    pays back the total of all weights. Big weights win often, but never many times in a row.
    """

    def choose(self, backends: list[Backend]) -> Backend:
        total = sum(backend.weight for backend in backends)
        for backend in backends:
            backend.current_weight += backend.weight
        winner = max(backends, key=lambda backend: backend.current_weight)
        winner.current_weight -= total
        return winner


class LoadBalancer:
    def __init__(self, backends: list[Backend], strategy: Strategy,
                 unhealthy_after: int = 2, healthy_after: int = 2) -> None:
        if not backends:
            raise ValueError("need at least one backend")
        names = [backend.name for backend in backends]
        if len(set(names)) != len(names):
            raise ValueError(f"backend names must be unique: {names}")
        for label, value in (("unhealthy_after", unhealthy_after),
                             ("healthy_after", healthy_after)):
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                raise ValueError(f"{label} must be an int >= 1, got {value!r}")
        self.backends = backends
        self.strategy = strategy
        self.unhealthy_after = unhealthy_after
        self.healthy_after = healthy_after

    def healthy_backends(self) -> list[Backend]:
        return [backend for backend in self.backends if backend.healthy]

    def acquire(self) -> Backend:
        """Choose a backend for a new request and count it as active."""
        healthy = self.healthy_backends()
        if not healthy:
            # Better to fail loudly than to send traffic to servers we believe are dead.
            raise LookupError("no healthy backends")
        backend = self.strategy.choose(healthy)
        backend.active += 1
        return backend

    def release(self, backend: Backend) -> None:
        """Call when a request finishes, successfully or not."""
        if backend.active < 1:
            raise ValueError(f"{backend.name} has no active requests to release")
        backend.active -= 1

    def report_health_check(self, backend: Backend, passed: bool) -> None:
        """Record one health-check result; flip the backend's state after enough in a row."""
        if passed:
            backend.passed_checks += 1
            backend.failed_checks = 0
            if not backend.healthy and backend.passed_checks >= self.healthy_after:
                backend.healthy = True
        else:
            backend.failed_checks += 1
            backend.passed_checks = 0
            if backend.healthy and backend.failed_checks >= self.unhealthy_after:
                backend.healthy = False
