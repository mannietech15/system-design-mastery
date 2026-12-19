# 21 · CDN & Edge Caching

> Answer users from a cache a few milliseconds away, keep your origin quiet, and make sure one page doesn't become a thousand cache entries.

![CDN topology and the edge's decision for each request](../assets/21-cdn-edge-caching.svg)

## The problem

Your server is in one region. A user on the other side of the world waits for every round trip to cross an ocean, and every one of your users, everywhere, lands on that one server. Most of what they ask for (product pages, images, scripts) is the same for everyone and changes rarely.

A **CDN** (content delivery network) runs caches, called **edges**, in many cities. Each user is routed to the nearest edge. If it has a fresh copy, it answers in milliseconds; only otherwise does it ask your server, the **origin**. The questions are the same as any cache's (how long is a copy good for, how do we refresh it cheaply) but they're answered with HTTP headers, and the mistakes cost real money in origin load and bandwidth.

## How it works

**Freshness.** The origin's `Cache-Control: max-age=60` says a response stays fresh for 60 seconds. Within that window the edge answers on its own: a **HIT**.

**Cheap revalidation.** When a copy expires, the edge doesn't have to download the page again. Every response carries an **ETag**, a version label like `"v7"`. The edge asks with `If-None-Match: "v7"`, meaning "I have v7; is that still current?" If it is, the origin answers **304 Not Modified** with headers only, no body, and the edge keeps its copy.

**Nobody waits on a refresh.** With `stale-while-revalidate=30`, for 30 seconds after expiry the edge serves the stale copy immediately and refreshes it in the background. The next request gets the new version, and no user ever waited for the origin.

**The cache key.** The edge has to decide which requests are "the same thing". By default that's the full URL. But real links carry tracking parameters (`?utm_source=newsletter`) and put query parameters in different orders. To a naive key, `/product/7?lang=en&utm_source=x` and `/product/7?utm_source=y&lang=en` are two different pages, each cached separately, each missing separately. **Normalizing the key**, by dropping tracking parameters and sorting the rest, merges them back into one.

## The code

All in [cdn.py](cdn.py):

- [`normalized_key`](cdn.py#L55-L79): strip tracking parameters, sort the rest by name (a repeated parameter keeps its values in the order sent, since `?sort=price&sort=date` may be a different page), lowercase the scheme and host, drop a default port (`:443` on https, `:80` on http), and rebuild. Non-UTF-8 query bytes stay distinct: `?q=caf%E9` and `?q=caf%E8` can be different searches. The path keeps its case: `/A` and `/a` can be different pages. `raw_key` is the naive version, kept so the demo can compare them.
- [`Origin.fetch`](cdn.py#L92-L99): a matching `If-None-Match` gets a 304 and costs no body bytes ([line 97](cdn.py#L97)).
- [`Edge.get`](cdn.py#L118-L136): the four outcomes in order: fresh HIT, STALE within the stale-while-revalidate window ([line 126](cdn.py#L126)), REVALIDATED (a 304) or MISS.
- [`_refresh`](cdn.py#L138-L142): the conditional request ([line 140](cdn.py#L140)). Turn off `use_etags` and every refresh downloads the whole page again.

## Run it

```bash
python demo.py
python demo.py --seed 7    # a different random run
python -m unittest
```

The demo is a simulation: 5 edges and 1 origin in memory, with skewed page popularity and pages changing every 2 to 20 minutes, all from seeded generators. The latencies are **stated assumptions**: 20 ms from a user to the nearest edge, 150 ms from an edge to the origin. Real output:

![Animated recording of python demo.py](../assets/demos/21-cdn-edge-caching.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: 5 edge caches + 1 origin; 50,000 requests over 10 minutes to 200 pages
            assumed round trips: user-edge 20 ms, edge-origin 150 ms

[1/4] Pages cached for 60 s (Cache-Control: max-age=60)
                       origin requests   avg latency
      no CDN                    50,000        170 ms
      with CDN                  10,565         52 ms

[2/4] Expired copies are revalidated with If-None-Match
      7,337 came back 304 Not Modified (no body). Origin bytes sent: 161 MB with ETags,
      528 MB without.

[3/4] Add stale-while-revalidate=30: requests that waited on the origin
      without: 10,565    with: 5,622 (1,994 of them a page's first request at that edge,
      the rest pages nobody asked for in over 90 s)

[4/4] Real links carry tracking parameters (?utm_source=...) in any order
      cache key = full URL:        hit rate 34.0%
      tracking stripped, sorted:   hit rate 78.8%

RESULT: the CDN cut origin requests from 50,000 to 10,565 and average latency from 170 to 52 ms.
        A careless cache key dropped the hit rate from 79% to 34% for the same pages.
```
<!-- demo-output:end -->

What to notice:

- **The CDN absorbed about 79% of requests** with just a 60-second max-age, and average latency fell from 170 to 52 ms, because most answers came from 20 ms away.
- **ETags cut origin bandwidth from 528 MB to 161 MB.** Most expired pages hadn't actually changed, so a 304 with no body was enough.
- **stale-while-revalidate roughly halved the requests that waited on the origin.** The ones still waiting were a page's very first request at an edge (1,994 of them) or pages so cold that nobody asked for them for over 90 seconds.
- **The cache key mattered more than anything else.** The same pages, requested through links with tracking parameters in any order, had a 34% hit rate with the raw URL as the key and 79% once the key was normalized.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`MAX_AGE, SWR = 300, 30`**: cache pages for 5 minutes instead of 1. What happens to origin load and latency? What's the catch?
   <details><summary>Answer</summary>

   <!-- predict: MAX_AGE, SWR = 60, 30 => MAX_AGE, SWR = 300, 30 -->
   ```text
   with CDN                   3,770         31 ms
   ```
   Origin requests fall from 10,565 to 3,770 and average latency from 52 to 31 ms. The catch isn't in the table: a page that changed a second after an edge cached it can now be served for up to 300 s. max-age is a promise that the content may be that old, so pick it per kind of content: long for images with versioned URLs, short for prices.
   </details>

2. **`EDGES = 50`**: the same users and traffic, spread over 50 edge locations instead of 5.
   <details><summary>Answer</summary>

   <!-- predict: EDGES, PAGES, REQUESTS, MINUTES = 5, => EDGES, PAGES, REQUESTS, MINUTES = 50, -->
   ```text
   with CDN                  27,188        102 ms
   ```
   Worse: 27,188 origin requests instead of 10,565. Each edge caches on its own, so each one has to miss once for every page, and each sees a tenth of the traffic, so its copies expire before the next request comes. More edges put the cache closer to users but split its hits. That is the problem tiered caches solve: regional caches between the edges and the origin, which this chapter leaves out.
   </details>

## Trade-offs

| Setting | Longer / on | Shorter / off |
|---|---|---|
| `max-age` | Fewer origin requests | Fresher content |
| `stale-while-revalidate` | Nobody waits on refreshes | Users never see slightly old content |
| ETags | Cheap 304 revalidations | Every refresh re-downloads the body |
| Normalizing the cache key | Higher hit rate | Risk of merging requests that really differ |

- **Normalize carefully.** Strip only parameters you *know* don't change the response. Drop `lang` by mistake and French users get English pages from cache.
- **Personalized responses must not be shared.** A response containing one user's data must be marked `private` or carry no shared caching, or the edge will hand one user's page to another.
- **Purging is your undo button.** A long `max-age` with no way to purge means a mistake stays live until it expires everywhere. Challenge 1 builds purge.
- **Separate browser and edge lifetimes** with `s-maxage`, which only shared caches like CDNs obey. Cache at the edge for minutes, where you can purge, and in browsers for seconds, where you can't. That's Challenge 2.
- **What this chapter leaves out:** `Vary` headers, tiered caches (edges in front of regional caches in front of the origin), and how users are routed to the nearest edge (DNS or anycast).

## How it's done in production

- **HTTP caching rules (RFC 9111):** a cache considers a response stale "after its age is greater than the specified number of seconds" in `max-age`. For shared caches like CDNs, `s-maxage` takes priority: "the maximum age specified by this directive overrides the maximum age specified by either the max-age directive" or the Expires header.
- **Conditional requests (RFC 9110):** "The "ETag" field in a response provides the current entity tag for the selected representation." `If-None-Match` sends stored entity tags so that servers can "send a 304 (Not Modified) response to indicate when one of those stored responses matches the selected representation."
- **stale-while-revalidate (RFC 5861):** "caches MAY serve the response in which it appears after it becomes stale, up to the indicated number of seconds", while they revalidate in the background.
- **Cloudflare's** documented default cache key is the full URL: scheme, host, and "URI with query string". That's exactly why tracking parameters and parameter order split the cache unless you customize the key.

## Interview angle

1. "How does a CDN make a site faster?" It serves cached responses from edges near users, cutting round-trip time, and absorbs most traffic so the origin isn't overloaded. *Likely follow-up:* what decides how long a response is cached? `Cache-Control` from the origin, usually `max-age` and `s-maxage`.
2. "A product page has a typo, and it's cached for an hour. What now?" Purge it from the CDN (by URL or path prefix), then fix the cache lifetimes: short browser caching, longer edge caching with purge. *Likely follow-up:* why short in browsers but long at the edge? You can purge the CDN, but not your users' browsers, so anything a browser keeps must expire on its own.
3. "What's an ETag, and why does it save money?" A version label for a response. Revalidating with `If-None-Match` gets a 304 with no body when nothing changed, so you pay for headers, not the whole page. *Likely follow-up:* how is an ETag different from `Last-Modified`? An ETag names an exact version. `Last-Modified` is a timestamp with one-second resolution, so it can miss two changes within the same second.
4. "Your CDN hit rate is low. Where do you look first?" The cache key: tracking parameters, query order, cookies or headers included in the key, then `Cache-Control` headers that disable caching, then how long-tail the traffic is. *Likely follow-up:* how do you fix tracking parameters in the key? Strip the parameters the origin ignores (like `utm_*`) from the cache key and sort the rest, so equivalent URLs share one cache entry.
5. "How do you cache personalized pages?" Mostly you don't share them. Cache the shared shell at the edge and fetch personal data separately, or vary by a coarse attribute (country, language), never by user. *Likely follow-up:* what goes wrong if you get this wrong? One user's personal page is cached and served to others, a real data leak. Mark personal responses `Cache-Control: private` or `no-store`.
6. "What does stale-while-revalidate buy you?" No user waits for a refresh: the edge answers with the slightly stale copy and updates it in the background. The cost is a brief window of old content. *Likely follow-up:* where wouldn't you use it? For anything that must never be shown out of date, such as prices at checkout or account balances.
7. "The origin goes down. Can the CDN keep serving?" If it's configured to serve stale content on errors, yes, for cached pages. That's a strong reason to keep edges warm with long lifetimes and purge on change. *Likely follow-up:* what about pages that weren't cached? Those fail. Make sure the most important pages are the ones kept warm, and make the error page itself cacheable.
8. "Why not cache everything for a day?" Content changes, and without reliable purging users see stale data for up to a day. Long lifetimes need versioned URLs (like `app.3f9a.js`) or purge-on-deploy. *Likely follow-up:* why do versioned URLs fix it? A deploy changes the file name, so browsers fetch the new file at once, and each old file can safely be cached forever.

## Red flags

What makes an interviewer mark you down on this topic:

- Caching personalized responses at a shared edge.
- Long cache lifetimes with no purge or versioned URLs.
- Ignoring the cache key, so tracking parameters or cookies destroy the hit rate.
- Re-downloading unchanged content instead of revalidating with ETags.

## Challenges

Build these yourself in the chapter's code, then run `python challenges.py`. Its tests fail until each challenge works, and pass when you've got it.

1. **Purge:** remove one page, or a whole path prefix, from an edge. *Hint:* the entries are keyed by `self.key(url)`; for a prefix, compare `urlsplit(key).path`.
2. **s-maxage:** let the edge cache longer than browsers do. *Hint:* decide the freshness lifetime once in `get`, preferring `s_maxage` when the origin sets it.

## Go further

- [RFC 9111](https://www.rfc-editor.org/rfc/rfc9111): HTTP caching, `max-age` and `s-maxage`.
- [RFC 9110 §8.8.3 and §13.1.2](https://www.rfc-editor.org/rfc/rfc9110): `ETag` and `If-None-Match`.
- [RFC 5861](https://www.rfc-editor.org/rfc/rfc5861): `stale-while-revalidate`.
- Cloudflare, [Cache keys](https://developers.cloudflare.com/cache/how-to/cache-keys/).
- Chapter [20 · Caching Strategies](../20-caching-strategies/): the same ideas inside your own servers.
