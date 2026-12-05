# Mock Interview 11 · Design a News Feed

> "Design the home timeline for a social network like Twitter: users follow each other, and each user sees the newest posts from everyone they follow."

Want to see the core of this design run? [Design 04: news feed](../designs/04-news-feed/) runs the same traffic through push, pull and a hybrid, and shows why pushing a celebrity's posts to every follower falls behind, why pulling everything makes every read expensive, and how the hybrid gets the good half of each.

## 1. Clarify (5 min)

- **What's in a timeline?** *The newest posts from accounts the user follows, newest first. No ranking for now.*
- **Scale?** *Assume 200 million daily active users, each opening the timeline 10 times a day, and 100 million posts a day.*
- **How fresh?** *A post should reach followers' timelines within a few seconds.*
- **The follow graph?** *Users follow up to a few thousand accounts, but some accounts have tens of millions of followers. Ask about this: it decides the design.*

## 2. Estimate (5 min)

- **Reads:** 200 million x 10 / 86,400 s is about **23,100 timeline reads per second**. At a 2x peak, about **46,300**.
- **Posts:** 100 million / 86,400 s is about **1,160 posts per second**, about 2,300 at peak.
- **Follows:** assume each user follows 200 accounts on average. Every follow is one follower for someone, so the average account also has **200 followers**.
- **Push cost** (copy every post to every follower): 1,160 x 200 is about **231,000 timeline writes per second**, about 463,000 at peak.
- **Pull cost** (read every followed account's posts on each read): 23,100 x 200 is about **4.6 million list reads per second**.
- **The celebrity:** one post from an account with 50 million followers is 50 million writes. Even a fleet doing 1 million writes a second needs **50 s** for that one post.
- **Timeline cache:** 800 post IDs of 8 bytes each is 6,400 bytes per user, so **1.3 TB** for every daily active user. Posts themselves, at about 300 bytes each, are 30 GB a day, about **10.9 TB a year**. Images and video live elsewhere (see the CDN below).

Reads outnumber posts 20 to 1, which argues for push. But the average hides the skew, and the skew is what breaks push.

## 3. API and data (5 min)

- `POST /posts {text, media_ids}` returns `{post_id}`
- `GET /timeline?before=<post_id>&limit=50` returns posts, newest first
- `POST /follows {author_id}`, `DELETE /follows/{author_id}`
- `posts(post_id, author_id, created_at, text)`: the **source of truth**, one list per author
- `follows(follower_id, author_id)`, indexed both ways (who I follow, who follows me)
- `timelines`: user ID to a list of post IDs, in a cache. **IDs only**, never copies of the text, so an edit or delete never has to reach millions of timelines.

## 4. High-level design (10 min)

```
POST /posts --> posts store (append to author's list: the truth)
                     |
                     +-- author has <= N followers --> fan-out queue --> workers --> timeline cache
                                                                                   (active users only)

GET /timeline --> timeline cache (hit, or rebuild from posts store on a miss)
                     + newest posts of followed authors with > N followers (pulled at read time)
                     --> merge, newest first --> fetch post bodies by ID --> client
```

## 5. Deep dives (15 min)

**Push, pull, or both?** ([Design 04](../designs/04-news-feed/), [chapter 06](../06-message-queue/))
Pushing every post to every follower makes reads one lookup, but in the Design 04 demo the most followed user's posts were 97 fan-out jobs each, the workers fell behind, and 6,307 jobs were still queued when traffic stopped. The worst post took 158 s to reach everyone, and ordinary posts waited in the same queue. Pulling everything had no lag but read 25.5 post lists per timeline read. The hybrid (push for authors with up to 1,000 followers, pull above that) made 10% of push's timeline writes and 49% of pull's list reads, with 0 s lag. The threshold moves cost between writes and reads: lowering it to 100 cut writes from 6,822 to 4,107 but raised list reads per timeline read from 12.4 to 17.9.

**Fan-out workers will run some jobs twice.** ([chapter 06](../06-message-queue/))
A queue delivers at least once: in the chapter 06 demo, a crash before the ack meant 2 messages were delivered twice. So a worker must be safe to repeat. Here that's easy: adding a post ID that's already in a timeline does nothing. Ack only after the writes, so a crash means a retry, never a lost delivery.

**Keep timelines for active users only.** ([chapter 02](../02-lru-cache/))
Most users don't read on a given day, so writing their timelines is wasted work. Keep timelines in an LRU cache and skip fan-out for anyone not in it: in the Design 04 demo, push skipped 734,278 deliveries to users who hadn't read lately, and the 26% of reads that missed rebuilt their timeline from the post lists. Skewed access is what makes a small cache work: in the chapter 02 demo, caching 1% of the keys answered 21% of requests, and 20% of the keys answered 69%. Because the post lists are the truth, a lost timeline costs a rebuild, not data.

**Sharding timelines and posts.** ([chapter 12](../12-database-sharding/), [chapter 03](../03-consistent-hashing/))
1.3 TB of timelines doesn't fit one machine. Shard timelines by user ID and posts by author ID, hashed: in the chapter 12 demo, range sharding on an increasing ID sent 100% of new writes to one shard, and hashing spread them evenly. Sharding by author has the hot-customer problem: when one customer placed 25% of the orders, its shard held 1.73x the average. A celebrity's post list is that shard. Use consistent hashing for the cache servers: adding a fifth server moved 16.6% of keys instead of 79.6% with `hash % N`.

**The celebrity's post list is a hot key.** ([chapter 20](../20-caching-strategies/))
With the hybrid, millions of readers pull the same few post lists, so cache them, and watch what happens when one expires. In the chapter 20 demo, a hot key expiring sent 41 reloads to the database at once. Single-flight sent 1 but made 41 requests wait, and XFetch refreshed it 0.84 s early with only 1 request waiting. For the post lists every reader pulls, refresh early.

**Images and video.** ([chapter 21](../21-cdn-edge-caching/))
Media is most of the bytes, and it never changes once uploaded, so serve it from a CDN. In the chapter 21 demo, the CDN cut origin requests from 50,000 to 10,565 and average latency from 170 to 52 ms. Get the cache key right: a careless one dropped the hit rate from 79% to 34% for the same files.

**How many fan-out workers?** ([chapter 26](../26-capacity-estimation/))
At the 463,000 timeline writes per second peak estimated above, and assuming one worker does 5,000 writes a second, about 93 workers would be 100% busy. Don't run them at 100%: in the chapter 26 demo, one worker at 95% busy made requests take 15.8x their work time, against 3.2x at 70%. At 70% busy, chapter 26's `workers_needed` gives **133 workers**. Pulling celebrities is what keeps this number sane: the 50-second celebrity post is gone from the queue entirely.

## 6. Follow-ups you'll get

1. **"How do you pick the push or pull threshold?"** Start with follower count, then measure. The [Feeding Frenzy paper](http://jeffterrace.com/docs/feeding-frenzy-sigmod10-web.pdf) (Silberstein et al., SIGMOD 2010) shows the cost-optimal choice is per producer and consumer pair, based on how often the producer posts and how often the consumer reads: a reader who checks constantly is worth pushing to.
2. **"A post is deleted. Does it have to leave millions of timelines?"** No. Timelines hold IDs, and bodies are fetched from the posts store at read time, so a deleted post simply isn't found. Filter it out when merging.
3. **"Someone unfollows an account."** Filter that author out at read time, and let their old posts age out of the timeline, or rebuild it, since the post lists are the truth.
4. **"An account crosses the threshold."** Switch it from push to pull. Posts already pushed stay where they are, and new ones are pulled. Because timelines are a cache, switching is safe in either direction.
5. **"How would you add ranking?"** Push and pull produce the candidates; a ranking model scores them. The design above is the first stage of a ranked feed.

## 7. Red flags interviewers notice

- Pushing every post to every follower without mentioning celebrities.
- Pulling everything on every read without estimating the read cost (4.6 million list reads a second here).
- Copying post text into timelines instead of IDs, so a delete or edit has to reach millions of copies.
- Treating timelines as the source of truth, so a lost cache node loses data.
- Ignoring that a queue can deliver a fan-out job twice.
