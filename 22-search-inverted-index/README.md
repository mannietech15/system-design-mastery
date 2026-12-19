# 22 · Inverted Index & Search

> Find every document containing some words without reading the documents, then put the best match first.

![Documents turned into postings lists, and a query that reads only its own lists](../assets/22-search-inverted-index.svg)

## The problem

A shop has 50,000 product titles, and a user types "waterproof trail running shoes". The obvious approach reads every title and checks for the words. That's fine for 50,000 titles, painful for 50 million, and it runs again on every keystroke of every user.

Even when you find the matches, you have a second problem: there may be a thousand of them, and the user looks at the first five. Which ones go first? "The title contains the most query words" sounds reasonable until a seller writes "shoes shoes shoes running running shoes" and lands at the top.

## How it works

**The inverted index.** Instead of storing "document, then its words", store "word, then its documents", like the index at the back of a book. For each word you keep a **postings list**: the sorted IDs of the documents containing it. Building it means reading every document once. After that, a query only reads the lists for its own words.

**Tokenizing.** Both documents and queries go through the same **tokenizer**: lowercase, split into words, drop **stop words** (very common words like "the" and "for" that appear everywhere and say nothing). If documents and queries were tokenized differently, "Shoes" would never match "shoes".

**AND queries are list intersections.** Documents containing "trail" AND "shoes" are the IDs in both lists. Because the lists are sorted, you can walk the two together in one pass, like merging in merge sort. Start from the shortest list: the answer can never be longer than it. When one list is far shorter than the other, binary-search the long one for each short-list ID instead of walking all of it. This is why a query's cost depends on its **rarest** word.

**Ranking with BM25.** **BM25** scores each matching document. It adds up, for every query word:

- **idf** (inverse document frequency): a word in few documents is worth much more than one in nearly all of them. "Lonuwa" (a model name) tells you a lot; "women" tells you little.
- **tf** (term frequency) with saturation: the first "shoes" in a title counts a lot, the fifth adds almost nothing. The parameter `k1` sets how fast credit flattens out.
- **length normalization**: a long document matches more words by accident, so its score is damped. The parameter `b` sets how much (0 means not at all, 1 means fully).

**Typeahead.** Keep the vocabulary sorted, and every word starting with a prefix sits in one contiguous block. Two binary searches find the block; then show the words with the most documents first.

## The code

All in [search.py](search.py):

- [`tokenize`](search.py#L42-L51): normalize Unicode, case fold, split on nonletters and nondigits, and drop stop words. Accents and the combining vowel signs of Hindi, Arabic and Thai are preserved; splitting Chinese, Japanese or Thai text into words is outside this example.
- [`InvertedIndex.add`](search.py#L67-L78): count each word once per document and append the ID to its postings list. IDs arrive in increasing order, so the lists stay sorted for free ([line 72](search.py#L77)).
- [`search_all`](search.py#L80-L104): sort the lists by length and start from the shortest ([line 88](search.py#L88)), then merge-walk each next list, or switch to binary search when it is more than 8 times longer ([line 85](search.py#L90)).
- [`_probe`](search.py#L106-L117): the binary-search intersection. It counts the steps a binary search takes, so the demo can report a fair "postings checked".
- [`bm25`](search.py#L119-L136): idf on [line 129](search.py#L129), saturating and length-normalized tf on [line 134](search.py#L134).
- [`complete`](search.py#L138-L148): two `bisect` calls find the block of words that start with the prefix.

## Run it

```bash
python demo.py
python demo.py --seed 7    # a different random run
python -m unittest
```

The demo is a simulation: 50,000 product titles generated from brands, made-up model names, colors, features and product types with a seeded generator. Real output:

![Animated recording of python demo.py](../assets/demos/22-search-inverted-index.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: 50,000 generated product titles, e.g. 'Nordic lonuwa green breathable packable headlamp for women'

[1/3] Find products containing every word. Reading all titles checks 50,000.
      query                              postings checked  found  same as scan
      waterproof trail running shoes               38,655  1,005          True
      lonuwa shoes                                    405      6          True
      The cost depends on the RAREST word: common words have long lists.

[2/3] Three new listings. Ranking them for the same query:
      position  count matching words        BM25
      1         keyword-stuffed listing     waterproof trail runner
      2         waterproof trail runner     plain running shoe
      3         plain running shoe          keyword-stuffed listing

[3/3] Typeahead over 1,548 distinct words, as the user types
      'w' -> women (16,699), waterproof (10,093), wide (9,791)
      'wa' -> waterproof (10,093), water (5,000), wapexsol (58)
      'wat' -> waterproof (10,093), water (5,000), watordri (45)

RESULT: a query with a rare word checked 405 postings instead of 50,000 titles,
        with identical results.
        Counting matches put the keyword-stuffed listing first; BM25 put the
        waterproof trail runner first.
```
<!-- demo-output:end -->

What to notice:

- **The index never read a title.** For "waterproof trail running shoes" it checked 38,655 postings entries and found the same 1,005 products as reading all 50,000 titles.
- **A rare word makes a query cheap.** "lonuwa shoes" checked only 405 postings: the model name's list is tiny, so each of its IDs was binary-searched in the long "shoes" list instead of walking that list.
- **Counting matches rewards spam.** The keyword-stuffed listing repeats the query words, so a naive count put it first. BM25 gives diminishing credit for repeats and damps its length, so it fell to last.
- **Typeahead is a range lookup, not a scan.** Each keystroke is two binary searches over 1,548 sorted words, then a sort of the small block that matched.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`"shoes " * 1000`**: the spammer repeats "shoes" 1,000 times instead of 15. Does it climb the BM25 ranking now?
   <details><summary>Answer</summary>

   <!-- predict: "shoes " * 15 => "shoes " * 1000 -->
   ```text
   1         keyword-stuffed listing     waterproof trail runner
   3         plain running shoe          keyword-stuffed listing
   ```
   No, it stays last. Saturation means the 1,000th "shoes" adds almost nothing, and length normalization damps a 1,000-word title hard. Counting matches still puts it first: with a naive score, more spam is always better.
   </details>

2. **`QUERY = "shoes for men"`**: a vague query, where none of the three new listings has "for" or "men". Who wins now?
   <details><summary>Answer</summary>

   <!-- predict: QUERY = "waterproof trail running shoes" => QUERY = "shoes for men" -->
   ```text
   shoes for men                                33,001  3,278          True
   1         keyword-stuffed listing     keyword-stuffed listing
   ```
   The spam wins under BM25 too. When "shoes" is the only word the three listings match, the 17 copies still score a little above one copy: saturation flattens repeats, it doesn't ignore them. BM25 beats spam by rewarding the *other* words a real listing matches, so it's only as good as the query. That's one reason real search engines also use signals the seller can't type, such as clicks and sales. Also note the cost: "shoes" and "for" are common, so the query checked 33,001 postings.
   </details>

## Trade-offs

| Choice | Gain | Cost |
|---|---|---|
| Inverted index | Queries read only their own lists | Memory for the index; every write updates many lists |
| Stop words removed | Smaller index, faster queries | "The Who" or "to be or not to be" can't be searched |
| BM25 ranking | Rare words and real relevance win | Must store term counts and document lengths |
| Higher `k1` | Repeated words keep counting | Easier to game by repeating words |
| Higher `b` | Long documents can't win by length | Long, genuinely relevant documents are penalized |

- **Writes are the price.** Adding one document touches one postings list per distinct word. The usual answer is to write new documents into small, separate, immutable **segments**, search all segments, and merge them in the background, rather than editing huge lists in place.
- **Positions cost space.** To search exact phrases ("running shoes" in quotes), you must also store where each word appears in each document. That's Challenge 1.
- **What this chapter leaves out:** stemming ("running" matches "run"), typo tolerance, compressing postings lists, sharding an index across machines (by document, so every shard answers every query), and learned ranking on top of BM25.

## How it's done in production

- **Elasticsearch** ranks text with BM25 by default: the similarity docs mark BM25 as "(default)", and for its parameters say of `k1` "The default value is `1.2`." and of `b` "The default value is `0.75`." Those are the defaults this chapter uses.
- **Apache Lucene**, the library under Elasticsearch, documents its `BM25Similarity` as "BM25 with these default values: k1 = 1.2, b = 0.75".

## Interview angle

1. "Design search for an online shop." Inverted index over tokenized titles and descriptions, AND queries by intersecting postings lists, BM25 for ranking, then business signals (stock, sales) on top. *Likely follow-up:* how does a new product become searchable? Buffer new documents into a small new index and make it searchable on a short refresh interval, so search is near real time, not instant.
2. "Why is a query with a rare word fast?" Its postings list is short, and the answer can't be longer than the shortest list. Intersect from the shortest list and binary-search the long ones. *Likely follow-up:* and an OR query? The opposite: its answer can be as long as all the lists combined, so OR queries on common words are the expensive ones.
3. "What does BM25 add over counting matching words?" Rare words weigh more (idf), repeated words saturate (k1), and long documents are damped (b). Counting alone rewards keyword stuffing. *Likely follow-up:* what would you tune first? k1 and b, against real queries with known good results, since the best values depend on your documents.
4. "How do you build typeahead?" A sorted vocabulary (or a trie) gives every word with a prefix as a contiguous range; rank by popularity. At scale, precompute the top completions for popular prefixes. *Likely follow-up:* how do you handle typos? Allow a small edit distance when matching words, often only when the exact prefix finds too few results.
5. "Your index doesn't fit on one machine. How do you split it?" By document: each shard indexes a subset of documents, every query goes to all shards, and a coordinator merges their top results. Splitting by word makes rare-word queries cheap but common-word queries hammer one shard. *Likely follow-up:* why does one slow shard matter? Every query waits for all shards, so the slowest one sets the latency. Replicas of each shard let you send the query to whichever copy is fastest.
6. "How do you support phrase queries?" Store each word's positions per document. A phrase matches when the second word sits one position after the first, and so on. *Likely follow-up:* what does storing positions cost? A bigger index, since each posting now holds a list of positions, not just a document ID and a count.
7. "Why remove stop words, and when is it wrong?" They're in nearly every document, so they cost a lot and rank nothing. But some queries are made of them ("The Who"), so you can keep them and let idf give them near-zero weight instead. *Likely follow-up:* what's stemming? Reducing words to a common root ("running" and "runs" to "run") so a query matches every form. It finds more matches but can join unrelated words.
8. "How would you update the index when a product is deleted?" Mark it deleted (a tombstone) and filter it from results; the space is reclaimed when segments are merged. Rewriting postings lists in place on every delete is too slow. *Likely follow-up:* why merge segments in the background rather than on each delete? Merging rewrites lists without the deleted entries. Doing it in batches keeps writes fast and spreads the cost.

## Red flags

What makes an interviewer mark you down on this topic:

- Proposing `LIKE '%shoes%'` (a full scan) over a large table for search.
- Ranking by number of matching words, with no idea of rare words or keyword stuffing.
- Tokenizing documents and queries differently.
- Ignoring how new and deleted documents reach the index.

## Challenges

Build these yourself in the chapter's code, then run `python challenges.py`. Its tests fail until each challenge works, and pass when you've got it.

1. **Phrase search:** `search_phrase("running shoes")` returns only documents where those words are adjacent and in order. *Hint:* in `add`, record the positions of each word in each document. Use `search_all` to get candidates, then keep a document if some start position `p` has the first word at `p`, the second at `p + 1`, and so on.
2. **OR queries:** `search_any("red blue")` returns every document with at least one of the words, sorted, without duplicates. *Hint:* `heapq.merge` merges already-sorted lists in one pass; skip an ID equal to the last one you kept.

## Go further

- Elasticsearch, [Similarity module](https://www.elastic.co/guide/en/elasticsearch/reference/current/index-modules-similarity.html): BM25 and its `k1` and `b` parameters.
- Apache Lucene, [BM25Similarity](https://lucene.apache.org/core/9_0_0/core/org/apache/lucene/search/similarities/BM25Similarity.html) (9.0 javadoc).
- Chapter [12 · Database Sharding](../12-database-sharding/): the same choices when one index is too big for one machine.
