# 05 · URL Shortener

> Turn a long URL into a short code, redirect fast, and don't let strangers walk through your users' links.

![Shorten and redirect paths](../assets/05-url-shortener.svg)

## The problem

"Design TinyURL" is the classic system design interview question, because it looks trivial and isn't. You need:

- **Short codes.** People type them, tweet them and print them on posters.
- **Fast redirects.** A link is created once and might be clicked millions of times, so this is a **read-heavy** system.
- **Codes that don't leak.** Short links get used for private documents, password-reset pages and unlisted videos. If someone can guess *other people's* codes, they can read those.

## How it works

**Base62.** A code is just a number written with 62 symbols (`0-9`, `a-z`, `A-Z`) instead of 10. Every one of them is safe in a URL. Seven characters give 62⁷, about 3.5 trillion, codes.

**Choosing the next code.** This is where designs differ, and the chapter implements two:

- **Sequential:** a counter, 1, 2, 3, ..., written in base62. Codes are as short as possible and never collide. But the codes are *in order*, so anyone who sees one can count upward and find every link made after it.
- **Random:** pick 7 random base62 characters. Nobody can predict them. But two links *can* draw the same code, so you must check before saving and retry on a **collision**. Collisions are rare at first and then grow with the square of the number of links. That's the **birthday problem**, the same maths that makes two people in a room of 23 share a birthday more often than not.

**Redirecting.** Look up the code and answer with an HTTP redirect to the long URL. Because most clicks go to a few popular links, a small cache in front of the store absorbs most of the reads. This chapter reuses chapter 02's `LRUCache` by importing it.

## The code

All in [url_shortener.py](url_shortener.py):

- [`encode_base62` / `decode_base62`](url_shortener.py#L36-L57): repeated `divmod` by 62, and back.
- [Line 29](url_shortener.py#L29) imports chapter 02's cache by adding its folder to the import path. Copying the code would mean two caches to fix when one has a bug.
- [`RandomCodes.next_code`](url_shortener.py#L85-L99): retries on collision instead of overwriting. Overwriting would silently send someone else's link to your URL.
- [`shorten`](url_shortener.py#L122-L127) refuses anything that isn't an `http(s)://` link to a site, whatever the case of the scheme ([`is_web_url`](url_shortener.py#L102-L112)). A shortener that accepts `javascript:` links lets attackers hide a script behind an innocent-looking URL.
- [`resolve`](url_shortener.py#L129-L139): cache first, then the store, then fill the cache.

## Run it

```bash
python demo.py
python demo.py --seed 7    # a different random run
python -m unittest
```

The demo is a simulation: the "database" is a dict, the "attacker" is a loop, and the clicks are generated with a fixed seed. Real output:

![Animated recording of python demo.py](../assets/demos/05-url-shortener.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: an in-memory URL shortener, a pretend attacker, and simulated clicks

[1/3] Base62: 62 symbols per character, so codes stay short
                     61 -> Z
                     62 -> 10
              1,000,000 -> 4c92
      3,521,614,606,207 -> ZZZZZZZ
      7 characters give 3,521,614,606,208 possible codes

[2/3] 1,000 links shortened. An attacker who has seen ONE code tries 10,000 others:
      sequential codes look like: 1 2 3 4 5 ... g8
      random codes look like:     E71Lhfe 8L6HLVy 5Br215d
      codes         strategy                             links found
      sequential    count upward from the known code             999
      random        guess random 7-character codes                 0

[3/3] 20,000 clicks, popular links clicked far more, LRU cache of 50 in front
      cache hit rate 46.3%; database reads 10,738 instead of 20,000

RESULT: counting upward from one known code found 999 of the 999 other links;
        10,000 random guesses at random codes found 0.
        A 50-entry cache kept 46% of clicks away from the database.
```
<!-- demo-output:end -->

Part 2 is the one to show your team. With sequential codes, an attacker who sees *one* link (`1`) and counts upward finds **every one** of the other 999. With random codes, 10,000 guesses found nothing: 1,000 links in 3.5 trillion possible codes means a guess hits about once in 3.5 billion tries.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`CODE_LENGTH = 3`**: random codes, but only 3 characters long. How many of the 10,000 random guesses find a link?
   <details><summary>Answer</summary>

   <!-- predict: CODE_LENGTH = 7 => CODE_LENGTH = 3 -->
   ```text
   3 characters give 238,328 possible codes
   random        guess random 3-character codes                38
   ```
   38. You can predict this without running anything: each guess hits with chance links / possible codes, 1,000 / 238,328, so 10,000 guesses should find about 42. Randomness only protects you when the code space is far bigger than the number of links: "unguessable" is a ratio, not a property of random codes.
   </details>

2. **`CODE_LENGTH = 4`**: one character more. How many links does the attacker find now?
   <details><summary>Answer</summary>

   <!-- predict: CODE_LENGTH = 7 => CODE_LENGTH = 4 -->
   ```text
   4 characters give 14,776,336 possible codes
   random        guess random 4-character codes                 2
   ```
   2, against about 0.7 expected. Each extra character multiplies the code space by 62, so it divides the attacker's success rate by 62. At 7 characters, 10,000 guesses would expect to find 0.000003 links. The attacker's only lever is more guesses, and that is what chapter 01's rate limiter takes away.
   </details>

## Trade-offs

| | Sequential counter | Random codes | Snowflake-style IDs |
|---|---|---|---|
| Code length | Shortest possible; grows slowly | Fixed (7 here) | ~11 base62 characters for a 64-bit ID |
| Collisions | Never | Must check and retry | Never |
| Guessable | Completely | No | Partly: they are ordered by time |
| Coordination between servers | One shared counter, a bottleneck | None, but the collision check needs the store | Each server needs a unique machine ID |

- **The birthday problem in numbers** (computed with the standard estimate n²/2N, where N = 62⁷): after 1 million links you'd expect essentially no collisions; after 100 million, about 1,400 in total; after 1 billion, about 142,000. Each one costs a retry, so the database must enforce uniqueness (a unique index on the code) even if the app checks first: two servers can pick the same code at the same moment.
- **Scaling a counter** without making it a single point of failure: hand each server a *range* of IDs (server 1 takes 1-10,000, server 2 takes 10,001-20,000, ...) and let it count locally. Codes stay short, but they are still guessable. Scramble the number before encoding it if that matters.
- **301 or 302?** A **301 (Moved Permanently)** is "heuristically cacheable": browsers and proxies may store it even without cache headers, and then skip your server on repeat clicks. You lose click analytics and can't change or disable the link later. A **302 (Found)** says the target is only temporary, so every click comes back to you. Most shorteners care about analytics and abuse takedowns, which favours 302.
- **What this chapter leaves out:** custom aliases, expiry, deleting links (which must also evict the cache entry, or the link keeps working), and abuse scanning of the target URLs.

## How it's done in production

- **Twitter's Snowflake** (2010) generated unique 64-bit IDs without a central counter. Per its README, an ID is a 41-bit timestamp in milliseconds since a custom epoch (enough for 69 years), a 10-bit configured machine ID (up to 1,024 machines), and a 12-bit sequence number that rolls over every 4,096 IDs per machine. IDs are roughly ordered by time, which makes them sortable but, like any ordered ID, partly guessable.
- **HTTP redirect semantics** (RFC 9110): a `301` response is "heuristically cacheable", meaning caches may store it unless told otherwise. A `302` means "the target resource resides temporarily under a different URI".

## Interview angle

1. "Design TinyURL." Clarify the scale first: links created per day, clicks per day, and how long links live. Then cover code generation (counter, ranges or random, with the collision maths), storage (a key-value lookup by code), a cache for the read-heavy path, and the redirect status code. *Likely follow-up:* how short can codes be? Work it out: 62⁶ is 56.8 billion and 62⁷ is 3.5 trillion, compared with your expected link count.
2. "Two users shorten the same URL. Same code or different?" Different codes are simpler and let each user see their own analytics. The same code saves space but needs a reverse index from URL to code, and leaks that someone else shortened it. *Likely follow-up:* if you do reuse codes, how do you find the existing one? A second index from URL (or a hash of it) to code, checked before making a new code. Keep it per owner, or you leak that someone else shortened the URL.
3. "How do you stop people from guessing private links?" Use random codes long enough that the space is mostly empty, plus rate limiting on misses (chapter 01). Sequential codes can't be made safe without scrambling. *Likely follow-up:* how long should random codes be? Long enough that the space stays mostly empty at your expected link count. The demo's 7 characters give about 3.5 trillion codes, so with 1,000 links a guess hits about once in 3.5 billion tries.
4. "The redirect service gets 100x the traffic of the shorten service. What do you do?" Scale them separately. Reads go through caches and read replicas; writes go to a smaller, consistent path. *Likely follow-up:* how stale can a cached redirect be? Links rarely change once created, so caches can keep them a long time. The exception is a disabled link, so keep lifetimes short enough that disabling one takes effect when you need it to.
5. "301 or 302?" 302 if you need analytics or the ability to disable links; 301 if you want browsers to skip you on repeat visits. *Likely follow-up:* can you change your mind later? Moving from 302 to 301 is easy. Going back is hard, because browsers that cached a 301 may never ask you again.
6. "Estimate the storage for 100 million new links a month, kept for 5 years." That is 6 billion links. With roughly 500 bytes per link (a long URL averages around 100 bytes, plus the code, owner, timestamps and index overhead), it comes to about 3 TB. Say your assumptions out loud; the interviewer cares about the method more than the exact number. *Likely follow-up:* and the request rates? 100 million a month is about 40 writes a second on average; at 100 reads per write that's about 4,000 redirects a second, with peaks several times higher.
7. "One link gets a million clicks a minute. What do you do?" Make sure that traffic never reaches the database: an in-memory cache per redirect server, and a CDN in front that can cache the redirect for a short time. Analytics must not be a synchronous write per click. Record clicks as events on a queue (chapter 06) and process them separately. *Likely follow-up:* how long can the CDN keep the redirect? Seconds to minutes: long enough to absorb the spike, short enough that disabling a malicious link takes effect quickly.
8. "How do you count clicks per link at that scale?" Not with `UPDATE links SET clicks = clicks + 1` per click: every click locks the same row, which serialises the hottest link. Emit click events, aggregate them in batches (say per link per minute), and write the totals. For "unique visitors", use an approximate counter such as HyperLogLog, which estimates distinct counts in a few kilobytes. *Likely follow-up:* how fresh do the counts need to be? For analytics, a minute or so behind is usually fine, which is what makes batching acceptable. Say that assumption and confirm it with the interviewer.

## Red flags

What makes an interviewer mark you down on this topic:

- Auto-increment codes with no mention of enumeration.
- Random codes with no plan for collisions.
- Choosing 301 without discussing analytics and link takedowns.
- Counting clicks with one database update per click.

## Challenges

Build these yourself in the chapter's code, then run `python challenges.py`. Its tests fail until each challenge works, and pass when you've got it.

1. **Custom aliases:** let users choose their own code, safely. *Hint:* validate against `ALPHABET`, and make generated codes skip anything already taken.
2. **Scrambled sequential codes:** keep a counter but make codes look unrelated. *Hint:* `pow(MULTIPLIER, -1, space)` is the modular inverse that undoes the scramble; pick a multiplier that's odd and not a multiple of 31.

## Go further

- Twitter, [Snowflake (2010 release)](https://github.com/twitter-archive/snowflake/tree/snowflake-2010): the 64-bit ID layout.
- [RFC 9110 §15.4.2](https://www.rfc-editor.org/rfc/rfc9110#section-15.4.2) and [§15.4.3](https://www.rfc-editor.org/rfc/rfc9110#section-15.4.3): `301 Moved Permanently` and `302 Found`.
- Chapter [02 · LRU Cache](../02-lru-cache/): the cache used here.
