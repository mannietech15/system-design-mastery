"""Demo: two classic distributed-lock bugs, and the fixes that stop them.

SIMULATION: one in-memory lock service, in-memory storage, and a clock we move by hand. A
"GC pause" is simply the clock jumping forward while a client does nothing. Output is the same
on every run.
"""

from __future__ import annotations

from distributed_lock import FencedStorage, LockService

TTL = 10.0  # seconds
PAUSE = 15.0  # part 3: how long A freezes (a GC pause) while it holds the lock


class SimulatedClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def release_bug(safe: bool) -> list[str]:
    """A's lease expires, B takes the lock, then A 'releases'. Who holds it afterwards?"""
    clock = SimulatedClock()
    locks = LockService(clock)
    lease_a = locks.acquire("invoice-7", "A", TTL)
    clock.now = 12.0  # A was slow; its lease expired at t=10
    locks.acquire("invoice-7", "B", TTL)
    if safe:
        locks.release(lease_a)
    else:
        locks.release_unchecked("invoice-7")
    working = ["B"]  # B still thinks it holds the lock
    if locks.acquire("invoice-7", "C", TTL) is not None:
        working.append("C")
    return working


def gc_pause(check_tokens: bool) -> tuple[bool | None, bool, str]:
    """(B's write went through, or None if B never got the lock; A's write; final file)."""
    clock = SimulatedClock()
    locks = LockService(clock)
    storage = FencedStorage(check_tokens=check_tokens)
    lease_a = locks.acquire("report", "A", TTL)
    clock.now = PAUSE  # A is frozen in a GC pause; its lease expires at t=TTL
    lease_b = locks.acquire("report", "B", TTL)
    b_wrote = None if lease_b is None else storage.write("report.csv", "written by B",
                                                        lease_b.token)
    clock.now = PAUSE + 1  # A wakes up, still believing it holds the lock
    stale = clock() >= lease_a.expires_at  # A's lease ran out while it was frozen
    a_wrote = storage.write("report.csv", "written by A" + (" (stale)" if stale else ""),
                            lease_a.token)
    return b_wrote, a_wrote, storage.data["report.csv"]


def main() -> None:
    print(f"SIMULATION: one lock service, lease TTL {TTL:g} s, simulated clock")
    print()

    clock = SimulatedClock()
    locks = LockService(clock)
    first = locks.acquire("job", "A", TTL)
    refused = locks.acquire("job", "B", TTL)
    clock.now = TTL
    after = locks.acquire("job", "B", TTL)
    print("[1/3] Leases")
    print(f"      t=0:  A acquires 'job' -> token {first.token}; B tries -> "
          f"{'refused' if refused is None else 'granted'}")
    print(f"      t=10: A never renewed, the lease expired; B tries again -> token {after.token}")
    print()

    print("[2/3] A's lease expired and B took the lock. Then A 'releases' it.")
    for label, safe in (("DEL without checking the owner", False),
                        ("release only if token matches", True)):
        working = release_bug(safe)
        print(f"      {label:<32} -> working at once: {', '.join(working)}")
    print()

    print(f"[3/3] A pauses for {PAUSE:g} s while holding the lock (TTL {TTL:g} s). "
          "B tries to take it and write.")
    print("      A wakes up and writes too:")
    outcome, b_got_lock = {}, True
    for label, check in (("storage ignores tokens", False), ("storage checks tokens", True)):
        b_wrote, a_wrote, final = gc_pause(check)
        outcome[check], b_got_lock = final, b_wrote is not None
        b_said = "B never got the lock" if b_wrote is None else (
            f"B's write {'ok' if b_wrote else 'rejected'}")
        print(f"      {label:<24} {b_said}, "
              f"A's write {'ok' if a_wrote else 'rejected'} -> file says '{final}'")
    print()
    if not b_got_lock:
        print("RESULT: the pause ended before the lease did, so B never got the lock and only A")
        print("        wrote. Safe this time, but nothing bounds how long a real pause can last.")
        return
    print("RESULT: a lease alone did not stop two clients writing. Without fencing, the file")
    print(f"        ended up '{outcome[False]}'. With fencing tokens the stale")
    print(f"        write was rejected and the file says '{outcome[True]}'.")


if __name__ == "__main__":
    main()
