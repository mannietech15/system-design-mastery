"""Run the chat app: ordering across servers, retries on a bad network, and flaky phones."""

from __future__ import annotations

import random

from chat_service import ChatService, Phone

PAIRS, SKEW = 1_000, 0.080  # question/reply pairs; chat-2's clock runs 80 ms behind chat-1's
MESSAGES, REQUEST_LOSS, REPLY_LOSS = 2_000, 0.2, 0.2  # part 2: a phone on a bad network
MEMBERS, GROUP_MESSAGES, OFFLINE, CRASH = 100, 300, 20, 0.05  # part 3: a group and its phones


class SimulatedClock:
    """Time only moves when the demo says so, so every run prints the same numbers."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def ordering(rng: random.Random) -> tuple[int, int]:
    """Replies sorted above their question: by server timestamp, and by sequence number."""
    clock = SimulatedClock()
    service = ChatService({"chat-1": 0.0, "chat-2": -SKEW}, clock)
    by_time = by_seq = 0
    for n in range(PAIRS):
        service.create(f"dm-{n}", [f"ana-{n}", f"ben-{n}"])
        clock.now += 1.0
        question = service.send(f"ana-{n}", f"dm-{n}", "lunch?", "q", via="chat-1")
        clock.now += rng.uniform(0.020, 0.500)  # ben answers 20 to 500 ms later
        reply = service.send(f"ben-{n}", f"dm-{n}", "yes!", "r", via="chat-2")
        by_time += reply.sent_at < question.sent_at
        by_seq += reply.seq < question.seq
    return by_time, by_seq


def flaky_network(dedupe: bool) -> tuple[int, int]:
    """(send attempts, messages stored) for MESSAGES messages on a lossy network."""
    rng, clock = random.Random(11), SimulatedClock()  # same losses for both runs
    service = ChatService({"chat-1": 0.0}, clock, dedupe_retries=dedupe)
    service.create("group", ["ana", "ben", "cat"])
    attempts = 0
    for n in range(MESSAGES):
        while True:
            attempts += 1
            clock.now += 0.5
            if rng.random() < REQUEST_LOSS:
                continue  # lost on the way in: nothing happened, so the phone resends
            service.send("ana", "group", f"message {n}", f"ana-msg-{n}", via="chat-1")
            if rng.random() >= REPLY_LOSS:
                break  # the phone got its ack
            # Lost on the way back: stored, but the phone can't know that. It resends.
    return attempts, len(service.history("ana", "group"))


def group_delivery(rng: random.Random) -> tuple[ChatService, dict[str, Phone]]:
    clock = SimulatedClock()
    service = ChatService({"chat-1": 0.0}, clock, visibility_timeout=30.0)
    users = [f"user-{n}" for n in range(MEMBERS)]
    service.create("team", users)
    phones = {user: Phone(service, user) for user in users}
    away = set(rng.sample(users, OFFLINE))  # these phones are off for the first half
    for n in range(GROUP_MESSAGES):
        clock.now += 2.0
        phones[rng.choice(users)].send("team", f"message {n}", f"m{n}", via="chat-1")
        for user, phone in phones.items():
            if (user in away and n < GROUP_MESSAGES // 2) or rng.random() < 0.7:
                continue  # offline, or simply not syncing this time
            phone.sync(crashes=lambda: rng.random() < CRASH)
    clock.now += 60.0  # past the visibility timeout: every unacked notice is visible again
    for phone in phones.values():
        phone.sync()
    return service, phones


def main() -> None:
    print("SIMULATION: an in-memory chat app built from chapters 06 and 13\n")
    rng = random.Random(42)

    by_time, by_seq = ordering(rng)
    print(f"[1/3] {PAIRS:,} chats: ana asks on chat-1, ben replies 20 to 500 ms later on chat-2,")
    print(f"      whose clock runs {SKEW * 1000:.0f} ms behind. Replies sorted ABOVE the question:")
    print(f"      by server timestamp: {by_time:,} ({by_time / PAIRS:.1%}); "
          f"by sequence number: {by_seq}\n")

    runs = {dedupe: flaky_network(dedupe) for dedupe in (False, True)}
    attempts = runs[True][0]
    print(f"[2/3] ana sends {MESSAGES:,} messages; {REQUEST_LOSS:.0%} of requests and "
          f"{REPLY_LOSS:.0%} of replies are lost,")
    print(f"      so her phone resends: {attempts:,} attempts in all. Messages stored:")
    for dedupe, label in ((False, "without client_message_id"), (True, "with client_message_id")):
        stored = runs[dedupe][1]
        print(f"      {label:<26} {stored:>6,}  ({stored - MESSAGES:,} duplicates)")
    print()

    service, phones = group_delivery(rng)
    sent = GROUP_MESSAGES * (MEMBERS - 1)
    handed_out = sum(p.notices for p in phones.values())
    stale = sum(p.stale_notices for p in phones.values())
    complete = sum(p.shown["team"] == service.history(u, "team") for u, p in phones.items())
    reads = sum(p.log_reads for p in phones.values())
    print(f"[3/3] A group of {MEMBERS} sends {GROUP_MESSAGES} messages. {OFFLINE} phones are "
          "offline for the first half,")
    print(f"      and every phone crashes before acking {CRASH:.0%} of the notices it handles")
    print(f"      notices sent: {sent:,}; handed out: {handed_out:,} "
          f"({handed_out - sent:,} redelivered after a crash)")
    print(f"      notices already covered by an earlier log read, dropped: {stale:,}")
    print(f"      log reads: {reads:,} (each one fetches every message missing from the screen)")
    print(f"      phones showing every message exactly once, in order: {complete} of {MEMBERS}")
    print()
    print(f"RESULT: timestamps from two clocks misordered {by_time / PAIRS:.1%} of replies; "
          f"sequence numbers, {by_seq}.")
    print(f"        Without deduplication, retries stored {runs[False][1] - MESSAGES:,} "
          f"duplicate messages; with it, {runs[True][1] - MESSAGES}.")
    print(f"        {handed_out - sent:,} redelivered notices later, {complete} of {MEMBERS} "
          "phones show every message once, in order.")


if __name__ == "__main__":
    main()
