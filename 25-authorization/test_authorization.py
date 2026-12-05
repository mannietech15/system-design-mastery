from __future__ import annotations

import itertools
import random
import unittest

from authorization import ACTIONS, DocumentAPI, Forbidden, NotFound, User, is_allowed
from url_shortener import RandomCodes, SequentialCodes

ALICE = User("alice", "acme")
BOB = User("bob", "acme")
ADMIN = User("root", "acme", is_admin=True)
EVE = User("eve", "globex")
EVE_ADMIN = User("boss", "globex", is_admin=True)


def api_with_doc(**options: bool) -> tuple[DocumentAPI, str]:
    api = DocumentAPI(SequentialCodes(), **options)
    return api, api.create(ALICE, "alice's plan")


class PolicyTest(unittest.TestCase):
    def test_owners_may_do_everything(self) -> None:
        api, doc_id = api_with_doc()
        self.assertEqual(api.read(ALICE, doc_id), "alice's plan")
        api.edit(ALICE, doc_id, "v2")
        api.share(ALICE, doc_id, BOB)
        api.delete(ALICE, doc_id)
        self.assertEqual(len(api), 0)

    def test_a_shared_reader_may_read_but_not_edit_delete_or_reshare(self) -> None:
        api, doc_id = api_with_doc()
        api.share(ALICE, doc_id, BOB)
        self.assertEqual(api.read(BOB, doc_id), "alice's plan")
        with self.assertRaises(Forbidden):
            api.edit(BOB, doc_id, "hacked")
        with self.assertRaises(Forbidden):
            api.delete(BOB, doc_id)
        with self.assertRaises(Forbidden):
            api.share(BOB, doc_id, ADMIN)

    def test_an_admin_may_read_and_delete_in_their_org_but_not_edit(self) -> None:
        api, doc_id = api_with_doc()
        self.assertEqual(api.read(ADMIN, doc_id), "alice's plan")
        with self.assertRaises(Forbidden):
            api.edit(ADMIN, doc_id, "changed")
        api.delete(ADMIN, doc_id)

    def test_nobody_crosses_orgs_not_even_an_admin(self) -> None:
        api, doc_id = api_with_doc()
        for outsider in (EVE, EVE_ADMIN):
            for attempt in (lambda u: api.read(u, doc_id), lambda u: api.delete(u, doc_id),
                            lambda u: api.edit(u, doc_id, "x")):
                with self.subTest(user=outsider.id), self.assertRaises(NotFound):
                    attempt(outsider)

    def test_an_owner_cannot_share_outside_their_org(self) -> None:
        api, doc_id = api_with_doc()
        with self.assertRaises(ValueError):
            api.share(ALICE, doc_id, EVE)
        with self.assertRaises(NotFound):
            api.read(EVE, doc_id)

    def test_an_unknown_action_is_an_error_not_a_quiet_yes_or_no(self) -> None:
        api, doc_id = api_with_doc()
        with self.assertRaises(ValueError):
            is_allowed(ALICE, "admin", api._docs[doc_id])


class HidingTest(unittest.TestCase):
    def test_a_forbidden_document_looks_exactly_like_a_missing_one(self) -> None:
        api, doc_id = api_with_doc()
        with self.assertRaises(NotFound) as forbidden:
            api.read(EVE, doc_id)
        with self.assertRaises(NotFound) as missing:
            api.read(EVE, "zzzz")
        self.assertEqual(str(forbidden.exception).replace(doc_id, "?"),
                         str(missing.exception).replace("zzzz", "?"))

    def test_with_hiding_off_a_forbidden_document_says_403(self) -> None:
        api, doc_id = api_with_doc(hide_existence=False)
        with self.assertRaises(Forbidden):
            api.read(EVE, doc_id)
        with self.assertRaises(NotFound):
            api.read(EVE, "zzzz")

    def test_a_reader_gets_403_while_a_stranger_still_gets_404(self) -> None:
        api, doc_id = api_with_doc(hide_existence=True)
        api.share(ALICE, doc_id, BOB)
        with self.assertRaises(Forbidden):
            api.edit(BOB, doc_id, "new")
        with self.assertRaises(NotFound):
            api.edit(EVE, doc_id, "new")


class BrokenAPITest(unittest.TestCase):
    def test_without_checks_any_logged_in_user_reads_and_edits_anything(self) -> None:
        # The IDOR bug itself, pinned down so the chapter's "before" is real.
        api, doc_id = api_with_doc(check=False)
        self.assertEqual(api.read(EVE, doc_id), "alice's plan")
        api.edit(EVE, doc_id, "owned")
        api.share(EVE, doc_id, EVE_ADMIN)
        self.assertIn(doc_id, api.list_readable(EVE))

    def test_random_ids_do_not_stop_a_reader_who_knows_the_id(self) -> None:
        api = DocumentAPI(RandomCodes(7, random.Random(3)), check=False)
        doc_id = api.create(ALICE, "secret")
        self.assertEqual(api.read(EVE, doc_id), "secret")


class EveryRequestTest(unittest.TestCase):
    def test_every_endpoint_agrees_with_the_policy_for_every_user_and_document(self) -> None:
        # The property the chapter teaches: no endpoint grants anything the policy doesn't.
        users = [ALICE, BOB, ADMIN, EVE, EVE_ADMIN]
        rng = random.Random(5)

        for owner, reader in itertools.product(users, repeat=2):
            share_reader = (
                reader.org == owner.org
                and reader != owner
                and rng.random() < 0.5
            )

            for user, action in itertools.product(users, ACTIONS):
                # A fresh document prevents deletion from affecting later tests.
                api = DocumentAPI(SequentialCodes())
                doc_id = api.create(owner, "doc")

                if share_reader:
                    api.share(owner, doc_id, reader)

                doc = api._docs[doc_id]
                expected = is_allowed(user, action, doc)

                endpoint = {
                    "read": lambda: api.read(user, doc_id),
                    "edit": lambda: api.edit(user, doc_id, "doc"),
                    "share": lambda: api.share(user, doc_id, owner),
                    "delete": lambda: api.delete(user, doc_id),
                }[action]

                with self.subTest(owner=owner.id, user=user.id, action=action):
                    if expected:
                        endpoint()
                        if action == "delete":
                            self.assertEqual(len(api), 0)
                    else:
                        if is_allowed(user, "read", doc):
                            self.assertRaises(Forbidden, endpoint)
                        else:
                            self.assertRaises(NotFound, endpoint)

                        if action == "delete":
                            self.assertEqual(len(api), 1)

    def test_the_list_endpoint_returns_exactly_what_the_user_may_read(self) -> None:
        api = DocumentAPI(SequentialCodes())
        mine = api.create(ALICE, "a")
        shared = api.create(BOB, "b")
        api.create(BOB, "not shared")
        api.create(EVE, "other company")
        api.share(BOB, shared, ALICE)
        self.assertEqual(sorted(api.list_readable(ALICE)), sorted([mine, shared]))
        self.assertEqual(len(api.list_readable(ADMIN)), 3)  # all of acme, none of globex

    def test_a_deleted_document_is_gone_for_its_owner_too(self) -> None:
        api, doc_id = api_with_doc()
        api.delete(ALICE, doc_id)
        with self.assertRaises(NotFound):
            api.read(ALICE, doc_id)

    def test_an_empty_store_lists_nothing(self) -> None:
        self.assertEqual(DocumentAPI(SequentialCodes()).list_readable(ALICE), [])


if __name__ == "__main__":
    unittest.main()
