"""Full-text search: an inverted index, BM25 ranking, and prefix typeahead.

Finding documents that contain "trail running shoes" by reading every document is too slow at
any real size. A search engine flips the problem around: for every word it keeps the list of
documents containing it, an *inverted index*, like the index at the back of a book. A query
then only touches the lists for its own words.

Reading order:
    1. tokenize                   - text -> lowercase words, minus very common "stop words".
    2. InvertedIndex.add          - build the postings lists.
    3. InvertedIndex.search_all   - documents containing every query word (list intersection),
                                    switching to binary search when one list is much shorter.
    4. InvertedIndex.bm25         - rank documents by relevance.
    5. InvertedIndex.complete     - typeahead: the most common words starting with a prefix.

Terms used below:
    postings list - for one word, the sorted IDs of the documents that contain it.
    term frequency (tf)  - how many times a word appears in one document.
    document frequency (df) - how many documents contain the word. Rare words say more.
    BM25          - a ranking formula: rewards rare words, gives diminishing credit for
                    repeating a word, and adjusts for document length.
"""

from __future__ import annotations

import bisect
import math
import operator
import re
import unicodedata
from collections import Counter

STOP_WORDS = {"a", "an", "and", "the", "for", "of", "with", "in", "on", "to", "is"}
JOINERS = "\u200c\u200d"  # zero-width non-joiner and joiner: invisible, but part of some words


def _normalize(text: str) -> str:
    # Preserve accents, but match composed and decomposed spellings equally.
    return unicodedata.normalize("NFC", text.casefold())


def tokenize(text: str) -> list[str]:
    # Hindi, Arabic and Thai write some vowels as combining marks, which `\W` counts as
    # punctuation. Keep them, or "हिन्दी" falls apart into single letters.
    # Persian also writes a zero-width non-joiner inside words: keep it (and the joiner) between
    # letters. A word cannot start with one, and the rstrip drops them at a word's end.
    spaced = re.sub(r"[\W_]",
                    lambda match: match[0] if _is_mark(match[0]) or match[0] in JOINERS else " ",
                    _normalize(text))
    words = (word.rstrip(JOINERS) for word in re.findall(r"[^\W_]\S*", spaced))
    return [word for word in words if word not in STOP_WORDS]


def _is_mark(character: str) -> bool:
    return unicodedata.category(character).startswith("M")


class InvertedIndex:
    def __init__(self) -> None:
        self.postings: dict[str, list[int]] = {}  # word -> sorted document IDs
        self.term_counts: dict[int, Counter[str]] = {}  # document -> word -> tf
        self.lengths: dict[int, int] = {}
        self.examined = 0  # postings entries looked at by the last search_all
        self._last_id = -1
        self._vocabulary: list[str] | None = None  # sorted words, rebuilt lazily for typeahead

    def add(self, doc_id: int, text: str) -> None:
        if doc_id in self.lengths:
            raise ValueError(f"document {doc_id} already indexed")
        if doc_id < self._last_id:
            raise ValueError("add documents in increasing ID order, so postings stay sorted")
        self._last_id = doc_id
        words = tokenize(text)
        counts = Counter(words)
        self.term_counts[doc_id], self.lengths[doc_id] = counts, len(words)
        for word in counts:
            self.postings.setdefault(word, []).append(doc_id)  # IDs only grow: still sorted
        self._vocabulary = None  # new words may have arrived

    def search_all(self, query: str) -> list[int]:
        """Documents containing EVERY query word, by intersecting sorted postings lists."""
        self.examined = 0
        lists = sorted((self.postings.get(w, []) for w in set(tokenize(query))), key=len)
        if not lists:
            return []
        # Start from the shortest list: the answer can never be longer than it.
        # Copy: returning the index's own list would let a caller edit the index.
        result, self.examined = list(lists[0]), len(lists[0])
        for other in lists[1:]:
            if len(other) > 8 * len(result):
                result = self._probe(result, other)
                continue
            merged, i, j = [], 0, 0
            while i < len(result) and j < len(other):  # walk both sorted lists once
                self.examined += 1
                if result[i] == other[j]:
                    merged.append(result[i])
                    i, j = i + 1, j + 1
                elif result[i] < other[j]:
                    i += 1
                else:
                    j += 1
            result = merged
        return result

    def _probe(self, short: list[int], long: list[int]) -> list[int]:
        """Intersect a short list with a much longer one by binary-searching the long one.

        Walking both costs about len(long) steps; this costs about len(short) * log2(len(long)).
        """
        found, low = [], 0
        for doc in short:
            low = bisect.bisect_left(long, doc, low)  # never search behind the last match
            self.examined += max(1, (len(long) - low).bit_length())  # steps of a binary search
            if low < len(long) and long[low] == doc:
                found.append(doc)
        return found

    def bm25(self, query: str, k1: float = 1.2, b: float = 0.75, top: int = 10) -> list[
            tuple[int, float]]:
        """Top documents for the query, scored with BM25 (any query word may match)."""
        top = _result_limit(top)
        total = len(self.lengths)
        average = sum(self.lengths.values()) / total if total else 0
        scores: dict[int, float] = {}
        for word in set(tokenize(query)):
            matches = self.postings.get(word, [])
            # idf: a word in few documents is worth much more than one in nearly all of them.
            idf = math.log(1 + (total - len(matches) + 0.5) / (len(matches) + 0.5))
            for doc in matches:
                tf = self.term_counts[doc][word]
                # tf saturates: the 10th "shoes" adds far less than the 1st. Long documents are
                # damped (b) so they don't win just by containing more words.
                norm = tf * (k1 + 1) / (tf + k1 * (1 - b + b * self.lengths[doc] / average))
                scores[doc] = scores.get(doc, 0.0) + idf * norm
        return sorted(scores.items(), key=lambda item: (-item[1], item[0]))[:top]

    def complete(self, prefix: str, top: int = 5) -> list[tuple[str, int]]:
        """Words starting with `prefix`, most documents first. Binary search, not a scan."""
        top = _result_limit(top)
        if self._vocabulary is None:
            self._vocabulary = sorted(self.postings)
        prefix = _normalize(prefix)  # use the same normalization as indexed words
        start = bisect.bisect_left(self._vocabulary, prefix)
        # The largest Unicode code point sorts after letters and digits in any alphabet.
        end = bisect.bisect_left(self._vocabulary, prefix + chr(0x10ffff))
        found = [(w, len(self.postings[w])) for w in self._vocabulary[start:end]]
        return sorted(found, key=lambda item: (-item[1], item[0]))[:top]


def _result_limit(top: int) -> int:
    try:
        limit = operator.index(top)
    except TypeError:
        raise ValueError(f"top must be a positive integer, got {top!r}") from None
    if isinstance(top, bool) or limit < 1:
        raise ValueError(f"top must be a positive integer, got {top!r}")
    return limit
