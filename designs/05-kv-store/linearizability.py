"""A linearizability checker: did the clients see a store that behaves like ONE plain dict?

Every client operation is recorded with the moment it was invoked and the moment its answer
came back. The history is **linearizable** if you can put all the operations in one order
that (a) a plain dict would give exactly the same answers in, and (b) respects real time: if
A returned before B was invoked, A comes first. Operations that overlapped in time may go
either way. This is the definition from Herlihy and Wing (1990).

Terms used below:
    pending  - an operation that never got an answer (it timed out). It may or may not have
               happened, so the checker may place it anywhere after its invocation, or drop it.
    locality - a history is linearizable if and only if each key's history is. So the checker
               checks one key at a time, which keeps every search small.

The search: try one allowed operation at a time. A stack saves the alternatives to try if we
hit a contradiction. We skip states (operations done, current value) that already failed.
Knossos (Jepsen's checker) and Porcupine answer the same question for real
databases, with faster searches.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass


@dataclass(frozen=True)
class Op:
    client: int
    kind: str  # "set", "append" or "get"
    key: str
    value: str | None  # set/append: the text written. get: the value read (None = missing)
    invoked: int  # a global event counter, not a clock, so "before" is never ambiguous
    returned: int | None  # None: pending, no answer ever came


def apply(op: Op, value: str | None) -> str | None:
    """The model: what ONE plain dict would hold for this key after the operation."""
    if op.kind == "set":
        return op.value
    if op.kind == "append":
        return (value or "") + (op.value or "")
    return value  # a read changes nothing


def linearizable(ops: list[Op]) -> bool:
    """True if one key's operations fit a single dict, in an order that respects real time."""
    # A pending read changed nothing and nobody saw its answer: it can't contradict anything.
    ops = [op for op in ops if not (op.kind == "get" and op.returned is None)]
    must_finish = sum(1 << i for i, op in enumerate(ops) if op.returned is not None)
    failed: set[tuple[int, str | None]] = set()

    def choices(done: int, value: str | None) -> Iterator[tuple[int, str | None]]:
        # Nothing may go before an op that had already returned when it was invoked.
        first_return = min(op.returned for i, op in enumerate(ops)
                           if op.returned is not None and not done >> i & 1)
        for i, op in enumerate(ops):
            if done >> i & 1 or op.invoked > first_return:
                continue
            if op.kind == "get" and op.value != value:
                continue  # this read can't go here: the dict would have answered differently
            yield done | 1 << i, apply(op, value)

    # Each generator pauses at yield. When we back up, it resumes with the next candidate
    # without keeping a list of all remaining operations at every depth.
    stack = [(0, None, choices(0, None))]
    while stack:
        done, value, remaining = stack[-1]
        if done & must_finish == must_finish:
            return True  # every answered op is placed; pending writes may simply never happen
        for next_done, next_value in remaining:
            if (next_done, next_value) in failed:
                continue
            stack.append((next_done, next_value, choices(next_done, next_value)))
            break
        else:  # every choice from here led to a contradiction
            failed.add((done, value))
            stack.pop()
    return False


def failing_keys(history: list[Op]) -> list[str]:
    """Every key whose operations are NOT linearizable. Locality makes one key at a time OK."""
    by_key: dict[str, list[Op]] = {}
    for op in history:
        by_key.setdefault(op.key, []).append(op)
    return sorted(key for key, ops in by_key.items() if not linearizable(ops))


def _reads_explained(ops: list[Op]) -> bool:
    # Every write's text is unique and ends in "," (the chaos workload makes sure), so a read's
    # value lists exactly which writes it saw. Each of those writes must still be here.
    written = {op.value for op in ops if op.kind != "get"}
    return all(piece + "," in written for op in ops if op.kind == "get" and op.value
               for piece in op.value.split(",")[:-1])


def shrink(ops: list[Op]) -> list[Op]:
    """Drop operations one at a time while the history still fails: a short, honest proof.

    Honest: never drop a write that a remaining read saw. Otherwise any read alone "fails",
    because nothing wrote what it read, and that proves nothing about the store.
    """
    if linearizable(ops):
        raise ValueError("this history is linearizable; there is nothing to shrink")
    shrinking = True
    while shrinking:  # repeat: dropping one op can make an op kept earlier droppable too
        shrinking = False
        for index in range(len(ops) - 1, -1, -1):
            smaller = ops[:index] + ops[index + 1:]
            if not linearizable(smaller) and _reads_explained(smaller):
                ops, shrinking = smaller, True
    return ops
