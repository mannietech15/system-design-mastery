"""An attacker with a normal login tries to read other people's documents, four ways."""

from __future__ import annotations

import random
from dataclasses import dataclass

from authorization import DocumentAPI, Forbidden, NotFound, User
from url_shortener import ALPHABET, RandomCodes, SequentialCodes, encode_base62

ORGS = ("acme", "globex", "initech")
USERS_PER_ORG, DOCS_PER_USER = 100, 10
GUESSES, LEAKED, PROBES = 10_000, 25, 2_000
CODE_LENGTH = 7  # characters in a random document ID


@dataclass
class World:
    api: DocumentAPI
    attacker: User
    ids: list[str]
    owner_of: dict[str, User]  # the demo's own record of who owns what, to score the attack
    shared_with_attacker: set[str]


def build(api: DocumentAPI) -> World:
    """3 companies x 100 users x 10 documents. 10% are shared with a colleague, and 3 colleagues
    share one each with the attacker, so the demo can show sharing still works."""
    rng = random.Random(42)
    users = [User(f"{org}-user{n}", org, is_admin=(n == 0))
             for org in ORGS for n in range(USERS_PER_ORG)]
    owner_of = {}
    for user in users:
        for n in range(DOCS_PER_USER):
            owner_of[api.create(user, f"{user.id} note {n}")] = user
    attacker = users[USERS_PER_ORG + 7]  # globex-user7: an ordinary, logged-in employee
    shared = set()
    # Pick by creation order, not by ID, so every world below shares the same documents.
    for doc_id in rng.sample(list(owner_of), len(owner_of) // 10):
        owner = owner_of[doc_id]
        reader = rng.choice([u for u in users if u.org == owner.org and u != owner])
        api.share(owner, doc_id, reader)
        if reader == attacker:
            shared.add(doc_id)
    for colleague in users[USERS_PER_ORG + 1:USERS_PER_ORG + 4]:  # 3 colleagues share with them
        doc_id = next(i for i, owner in owner_of.items() if owner == colleague)
        api.share(colleague, doc_id, attacker)
        shared.add(doc_id)
    return World(api, attacker, list(owner_of), owner_of, shared)


def attack(world: World, doc_ids: list[str]) -> tuple[list[str], int, int]:
    """Try to read each ID. Returns (others' documents read, 403 answers, 404 answers)."""
    stolen: list[str] = []
    forbidden = missing = 0
    for doc_id in doc_ids:
        try:
            world.api.read(world.attacker, doc_id)
        except Forbidden:
            forbidden += 1
            continue
        except NotFound:
            missing += 1
            continue
        owner = world.owner_of[doc_id]
        if owner != world.attacker and doc_id not in world.shared_with_attacker:
            stolen.append(doc_id)
    return stolen, forbidden, missing


def main() -> None:
    users, docs = len(ORGS) * USERS_PER_ORG, len(ORGS) * USERS_PER_ORG * DOCS_PER_USER
    print(f"SIMULATION: an in-memory document API, {len(ORGS)} companies, {users:,} users, "
          f"{docs:,} documents.")
    print("            The attacker is an ordinary employee with a valid login.\n")
    rng = random.Random(7)
    guesses = ["".join(rng.choices(ALPHABET, k=CODE_LENGTH)) for _ in range(GUESSES)]

    naive = build(DocumentAPI(SequentialCodes(), check=False))
    counting = [encode_base62(n) for n in range(1, docs + 1_001)]  # their own IDs show the pattern
    by_counting, _, _ = attack(naive, counting)  # missing IDs simply answer 404
    companies = {naive.owner_of[doc_id].org for doc_id in by_counting}
    print("[1/4] Only the login is checked. IDs are sequential, so the attacker counts upward:")
    print(f"      read {len(by_counting):,} documents belonging to other people, "
          f"in {len(companies)} of {len(ORGS)} companies\n")

    hidden = build(DocumentAPI(RandomCodes(CODE_LENGTH, random.Random(1)), check=False))
    # A leak only counts if the attacker had no right to the document: skip their own and
    # the ones shared with them, whatever the seed picks.
    others = [i for i in hidden.ids if hidden.owner_of[i] != hidden.attacker
              and i not in hidden.shared_with_attacker]
    leaked = rng.sample(others, LEAKED)
    guessed, *_ = attack(hidden, guesses)
    via_leaks, *_ = attack(hidden, leaked)
    print(f"[2/4] Only the login is checked. IDs are random, {CODE_LENGTH} characters:")
    print(f"      {GUESSES:,} guessed IDs: read {len(guessed)} documents")
    print(f"      {LEAKED} IDs seen in shared links, emails and logs: read {len(via_leaks)} of "
          f"{LEAKED}\n")

    secure = build(DocumentAPI(RandomCodes(CODE_LENGTH, random.Random(1))))
    stolen, _, refused = attack(secure, secure.ids)
    allowed = len(secure.api.list_readable(secure.attacker))
    print("[3/4] Every request is checked against the policy, deny by default.")
    print(f"      The attacker tries all {len(secure.ids):,} real IDs: read {len(stolen)} "
          "documents that aren't theirs.")
    print(f"      Refused {refused:,}; still readable: their {DOCS_PER_USER} own and "
          f"{allowed - DOCS_PER_USER} shared with them\n")

    loud = build(DocumentAPI(RandomCodes(CODE_LENGTH, random.Random(1)), hide_existence=False))
    probes = loud.ids[:PROBES] + guesses[:PROBES]  # real IDs and made-up ones, mixed
    _, loud_403, loud_404 = attack(loud, probes)
    _, quiet_403, quiet_404 = attack(secure, secure.ids[:PROBES] + guesses[:PROBES])
    print(f"[4/4] What does a refusal SAY? {2 * PROBES:,} probes: {PROBES:,} real IDs, "
          f"{PROBES:,} made up")
    print("      'not yours' answered as        403s      404s   real IDs it revealed")
    print(f"      403 Forbidden            {loud_403:>10,} {loud_404:>9,} {loud_403:>22,}")
    print(f"      404 Not Found            {quiet_403:>10,} {quiet_404:>9,} {quiet_403:>22,}\n")

    print(f"RESULT: checking only the login let one employee read {len(by_counting):,} "
          "other people's documents.")
    print(f"        Random IDs hid them until IDs leaked ({len(via_leaks)} of {LEAKED} read).")
    print(f"        Checking every request: {len(stolen)}.")


if __name__ == "__main__":
    main()
