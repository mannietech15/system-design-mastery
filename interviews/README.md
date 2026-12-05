# Mock Interviews

Eleven classic system design interview questions, each answered the way a strong candidate would answer it in 45 minutes. Every deep dive links to a chapter you can run, so you don't just say "use consistent hashing": you know what it does to 10,000 keys because you watched it.

| # | Prompt | Chapters it draws on |
|---|---|---|
| 1 | [Design a rate limiter](01-rate-limiter.md) | 01, 13, 04 |
| 2 | [Design TinyURL](02-url-shortener.md) | 05, 02, 12, 01, 20, 21 |
| 3 | [Design a distributed cache](03-distributed-cache.md) | 02, 03, 15, 17, 20 |
| 4 | [Design a key-value store](04-key-value-store.md) | 03, 08, 11, 15, 17, 18, 19 |
| 5 | [Design a payment system](05-payment-system.md) | 13, 06, 14, 09, 19, 24 |
| 6 | [Design a notification service](06-notification-service.md) | 06, 13, 07, 01, 23, 24 |
| 7 | [Design "nearby drivers"](07-nearby-drivers.md) | 16, 12, 02, 23 |
| 8 | [Design a job scheduler](08-job-scheduler.md) | 09, 10, 06, 13 |
| 9 | [Design a coordination service](09-coordination-service.md) | 10, 18, 09, 11, 19 |
| 10 | [Design a chat app](10-chat-app.md) | 06, 04, 12, 13, 19, 21, 22 |
| 11 | [Design a news feed](11-news-feed.md) | 06, 02, 12, 03, 20, 21, 26 |

## How to use these

1. **Read only the prompt.** Set a 45-minute timer and design it yourself, out loud or on paper.
2. **Then read the walkthrough** and compare. The gaps between yours and this one are what to study next.
3. **Run the chapter demos it links to,** so you can quote real behaviour instead of buzzwords.
4. **Answer the follow-ups** without looking. Those are where interviews are actually decided.

## The shape of every answer

Every walkthrough follows the structure interviewers expect, with a rough time budget:

| Step | Minutes | What you're showing |
|---|---|---|
| Clarify requirements | 5 | You don't build the wrong thing |
| Estimate the scale | 5 | You know which numbers drive the design |
| API and data model | 5 | You can define the system's contract |
| High-level design | 10 | You can put the parts together |
| Deep dives | 15 | You understand the hard parts, not just the boxes |
| Wrap-up: bottlenecks and trade-offs | 5 | You know your design's weaknesses |

The numbers in the estimates are **assumptions stated out loud**, which is what interviewers want. The arithmetic is real; change an assumption and redo it.
