"""Tests for search.py."""

from __future__ import annotations

import random
import unittest

from search import InvertedIndex, tokenize


def index_of(*texts: str) -> InvertedIndex:
    index = InvertedIndex()
    for doc_id, text in enumerate(texts):
        index.add(doc_id, text)
    return index


class TokenizeTest(unittest.TestCase):
    def test_unicode_letters_and_canonical_equivalence(self) -> None:
        self.assertEqual(tokenize("Café Café 東京 Müller"), ["café", "café", "東京", "müller"])
        index = index_of("東京 Café", "東京駅 Café", "𐐀𐐁")
        self.assertEqual(index.search_all("café"), [0, 1])
        self.assertEqual({w for w, _ in index.complete("東")}, {"東京", "東京駅"})
        self.assertEqual(len(index.complete("𐐨")), 1)

    def test_combining_marks_stay_inside_their_word(self) -> None:
        self.assertEqual(tokenize("हिन्दी भाषा"), ["हिन्दी", "भाषा"])
        self.assertEqual(tokenize("كِتَاب, ที่"), ["كِتَاب", "ที่"])
        self.assertEqual(tokenize("I \u2764\ufe0f shoes"), ["i", "shoes"])  # an emoji's mark

    def test_a_joiner_inside_a_word_keeps_it_whole(self) -> None:
        word = "\u0645\u06cc\u200c\u0631\u0648\u0645"  # Persian "I go", one word
        self.assertEqual(tokenize(word), [word])
        self.assertEqual(tokenize("a\u200db"), ["a\u200db"])

    def test_a_joiner_at_the_edge_of_a_word_or_alone_is_dropped(self) -> None:
        self.assertEqual(tokenize("\u200cabc\u200c def\u200d\u200c"), ["abc", "def"])
        self.assertEqual(tokenize("abc \u200c \u200d def"), ["abc", "def"])
        self.assertEqual(tokenize("\u200c"), [])

    def test_lowercases_splits_and_drops_stop_words(self) -> None:
        self.assertEqual(tokenize("The Red-Shoes, for RUNNING!"), ["red", "shoes", "running"])


class IndexTest(unittest.TestCase):
    def test_postings_are_sorted_document_ids(self) -> None:
        index = index_of("red shoes", "blue shoes", "red hat")
        self.assertEqual(index.postings["shoes"], [0, 1])
        self.assertEqual(index.postings["red"], [0, 2])

    def test_ranked_search_and_typeahead_require_a_positive_integer_limit(self) -> None:
        index = index_of("red shoe", "red hat", "red sock")
        for query in (index.bm25, index.complete):
            for top in (-1, 0, 2.5, True, "2"):
                with self.subTest(query=query.__name__, top=top):
                    with self.assertRaises(ValueError) as error:
                        query("red", top=top)
                    self.assertIn(repr(top), str(error.exception))
            self.assertEqual(len(query("red", top=1)), 1)

    def test_invalid_limit_is_rejected_even_without_matches(self) -> None:
        index = InvertedIndex()
        for query in (index.bm25, index.complete):
            with self.subTest(query=query.__name__), self.assertRaises(ValueError):
                query("", top=0)

    def test_integer_like_limits_still_work(self) -> None:
        class One:
            def __index__(self) -> int:
                return 1

        index = index_of("red shoe", "red hat")
        for query in (index.bm25, index.complete):
            with self.subTest(query=query.__name__):
                self.assertEqual(query("red", top=One()), query("red", top=1))

    def test_documents_must_arrive_in_order_and_once(self) -> None:
        index = index_of("a b", "c d")
        with self.assertRaises(ValueError):
            index.add(0, "again")
        with self.assertRaises(ValueError):
            index.add(1, "duplicate")


class SearchAllTest(unittest.TestCase):
    def test_returns_documents_with_every_word(self) -> None:
        index = index_of("red running shoes", "red hat", "blue running shoes", "red shoes")
        self.assertEqual(index.search_all("red shoes"), [0, 3])
        self.assertEqual(index.search_all("purple"), [])
        self.assertEqual(index.search_all("the and"), [])

    def test_search_without_terms_resets_examined(self) -> None:
        index = index_of("red shoes", "red hat", "blue shoes")
        for query in ("the and", ""):
            with self.subTest(query=query):
                self.assertEqual(index.search_all("red shoes"), [0])
                self.assertGreater(index.examined, 0)
                self.assertEqual(index.search_all(query), [])
                self.assertEqual(index.examined, 0)

    def test_single_word_result_is_a_copy(self) -> None:
        index = InvertedIndex()
        index.add(1, "red cat")
        index.add(2, "blue cat")
        result = index.search_all("cat")
        result.remove(1)
        self.assertEqual(index.search_all("cat"), [1, 2])

    def test_matches_a_full_scan_on_random_text(self) -> None:
        rng = random.Random(4)
        vocabulary = [f"w{n}" for n in range(60)]
        texts = [" ".join(rng.choices(vocabulary, k=6)) for _ in range(2000)]
        index = index_of(*texts)
        for _ in range(50):
            query = " ".join(rng.sample(vocabulary, rng.randint(1, 3)))
            words = set(tokenize(query))
            expected = [d for d, t in enumerate(texts) if words <= set(tokenize(t))]
            self.assertEqual(index.search_all(query), expected, query)

    def test_a_rare_word_keeps_the_search_cheap(self) -> None:
        texts = ["common word"] * 5000 + ["common rare"]
        index = index_of(*texts)
        self.assertEqual(index.search_all("rare common"), [5000])
        self.assertLess(index.examined, 50)

    def test_randomized_search_and_complete_match_brute_force(self) -> None:
        words = [
            "apple", "apricot", "banana", "band", "cat", "catalog",
            "dog", "door", "rare", "zebra", "the", "and", "of",
        ]
        # Skew weights so common words have >8x longer postings than rare ones,
        # exercising both merge-walk and binary-search probing in search_all().
        weights = [30, 12, 25, 10, 20, 8, 18, 6, 1, 2, 15, 15, 15]
        prefixes = ["", "a", "ap", "ba", "ca", "d", "r", "z", "zz", "AP"]
        for seed in range(10):
            rng = random.Random(seed)
            docs = [" ".join(rng.choices(words, weights=weights, k=rng.randint(1, 5)))
                    for _ in range(120)]
            index = index_of(*docs)
            doc_sets = [set(tokenize(text)) for text in docs]

            for _ in range(25):
                q_words = rng.choices(words, k=rng.randint(1, 3))
                query = " ".join(q_words)
                terms = set(tokenize(query))
                expected = ([d for d, s in enumerate(doc_sets) if terms <= s]
                            if terms else [])
                self.assertEqual(index.search_all(query), expected, (seed, query))

            # Explicit rare + common query to guarantee the probing path runs.
            probed = index.search_all("rare apple")
            expected_probed = [d for d, s in enumerate(doc_sets) if {"rare", "apple"} <= s]
            self.assertEqual(probed, expected_probed, seed)

            all_counts: dict[str, int] = {}
            for s in doc_sets:
                for w in s:
                    all_counts[w] = all_counts.get(w, 0) + 1
            for prefix in prefixes:
                top = rng.choice([2, 5, 20])
                low = prefix.lower()
                expected_complete = sorted(
                    ((w, c) for w, c in all_counts.items() if w.startswith(low)),
                    key=lambda item: (-item[1], item[0]),
                )[:top]
                self.assertEqual(index.complete(prefix, top=top), expected_complete, (seed, prefix))


class Bm25Test(unittest.TestCase):
    def test_rare_words_count_more_than_common_ones(self) -> None:
        index = index_of(*(["shoes"] * 50), "trail")
        ranked = [doc for doc, _ in index.bm25("trail shoes", top=51)]
        self.assertEqual(ranked[0], 50)  # the one "trail" doc beats all 50 "shoes" docs

    def test_repeating_a_word_has_diminishing_returns(self) -> None:
        index = index_of("shoes " * 30, "shoes waterproof trail", *(["hat"] * 20))
        ranked = [doc for doc, _ in index.bm25("waterproof trail shoes")]
        self.assertEqual(ranked[0], 1)

    def test_no_match_gives_no_results(self) -> None:
        self.assertEqual(index_of("red hat").bm25("shoes"), [])


class CompleteTest(unittest.TestCase):
    def test_prefix_suggestions_most_common_first(self) -> None:
        index = index_of("water bottle", "waterproof jacket", "waterproof boots", "wallet")
        self.assertEqual(index.complete("wat"), [("waterproof", 2), ("water", 1)])
        self.assertEqual(index.complete("zzz"), [])
        # Regression test: the prefix wasn't lowercased like the indexed words, so "Wat" found
        # nothing.
        self.assertEqual(index.complete("Wat"), index.complete("wat"))

    def test_new_documents_update_suggestions(self) -> None:
        index = index_of("water")
        index.complete("wa")
        index.add(1, "wallet")
        self.assertIn(("wallet", 1), index.complete("wa"))


if __name__ == "__main__":
    unittest.main()
