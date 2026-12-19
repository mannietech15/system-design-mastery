# Runnable designs

The chapters each teach one building block. A design wires several of them together into one service and runs it under traffic, so you can watch a whole interview answer work, not just its parts.

Every design imports its chapters unchanged: nothing is copied or re-implemented. Like the chapters, each one has a demo whose real output is in its README, and tests.

| # | Design | Built from | What the demo shows |
|---|---|---|---|
| 01 | [URL shortener](01-url-shortener/) | 01, 02, 03, 05 | 85% of 100,000 redirects never reach the database; a new cache server raises database reads 51% with a hash ring and 179% with `hash % N`; a scraper's 10,000 guesses find 0 links |
| 02 | [Chat app](02-chat-app/) | 06, 13 | Clocks 80 ms apart misorder 11.6% of replies, sequence numbers 0; lost replies make 495 duplicate messages without a `client_message_id`, 0 with one; 100 crash-prone phones all show every message once, in order |
| 03 | [Payment system](03-payment-system/) | 06, 13, 14 | 525 of 2,000 orders charged more than once without idempotency keys, 188 with keys at the API only, 0 with the same key passed to the card provider; calling a timeout a failure charges 93 customers for failed orders; reconciliation refunds all 732 extra charges |
| 04 | [News feed](04-news-feed/) | 02, 06 | Pushing to every follower falls 158 s behind because of a few celebrities; pulling reads 25.5 post lists per timeline; the hybrid has no lag with 10% of push's writes and 49% of pull's reads, and all three show 10,000 of 10,000 users the same timeline |
| 05 | [Key-value store you can't break](05-kv-store/) | 03, 13, 18 | 50 seeded runs of crashes and partitions, and a linearizability checker finds 50 of 50 runs correct; reads from a leader's own copy fail 29 runs and skipping retry dedupe fails 9, each with a proof of at most 3 requests |

Designs 01 to 05 each pair with a [mock interview](../interviews/): the interview gives the full 45-minute answer, and the design runs its core.
