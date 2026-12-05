# Mock Interview 10 · Design a Chat App

> "Design a one-to-one and small-group chat app, like WhatsApp or Messenger."

Want to see the core of this design run? [Design 02: chat app](../designs/02-chat-app/) puts ordering, retries and delivery under clock drift, packet loss and crashing phones, and shows why the conversation log, not the delivery queue, is the source of truth.

## 1. Clarify (5 min)

- **Features?** *1:1 and group chats (up to 100 members), online presence, delivery receipts, history on every device.*
- **Scale?** *Assume 50 million daily active users, each sending 40 messages a day.*
- **Ordering?** *Messages within one conversation must appear in the same order for everyone.*
- **Retention?** *Keep history for 5 years.*

## 2. Estimate (5 min)

- **Messages:** 50 million × 40 = **2 billion a day**, about **23,000 per second** on average.
- **Storage:** at about 200 bytes per message, **400 GB a day**, roughly **730 TB over 5 years**, before replication.
- **Connections:** tens of millions of open persistent connections at peak.

## 3. API and data (5 min)

- Persistent connection (WebSocket): `send {conversation_id, client_message_id, text}`, `ack {message_id}`
- `messages(conversation_id, sequence, sender, text, sent_at)`, partitioned by `conversation_id`

## 4. High-level design (10 min)

```
clients <==WebSocket==> connection servers (behind load balancers)
                               |
                               v
                    chat service --> message store (sharded by conversation_id)
                               |
                               +--> per-recipient delivery queues --> online: push over socket
                                                                       offline: push notification
```

## 5. Deep dives (15 min)

**Holding millions of connections.** ([chapter 04](../04-load-balancer/))
Connections are long-lived, so balance them with least connections rather than round robin, and drain a server gracefully before deploys. When a connection server dies, clients reconnect and resume from their last acknowledged message.

**Ordering within a conversation.** ([chapter 06](../06-message-queue/))
Partition by `conversation_id`: one ordered stream per conversation, and a sequence number assigned in one place. Parallelism comes from having millions of conversations, not from splitting one.

**Storage.** ([chapter 12](../12-database-sharding/))
Shard messages by `conversation_id` so loading a chat's history hits one shard, and order within it by sequence number. Never shard by message timestamp: in the chapter 12 demo, range sharding on an increasing key sent 100% of new writes to one shard.

**Your own message must not vanish.** ([chapter 19](../19-database-replication/))
If history reads go to replicas, a user who sends a message and reopens the chat can land on a replica that hasn't received it yet. In the chapter 19 demo, 101 of 200 users reading 50 ms after a write saw old data; a read-your-writes token (read from the primary until the replica has caught up to your last write) fixed all 101.

**No duplicates on retry.** ([chapter 13](../13-idempotency-and-retries/))
Phones on bad networks resend constantly. The client attaches a `client_message_id`, and the server stores each `(conversation, client_message_id)` once, so a retry returns the existing message instead of posting it twice.

## 6. Follow-ups you'll get

1. **"Group of 100: how does one message reach everyone?"** Write it once to the conversation, then fan out a small delivery notice to each member's delivery queue.
2. **"Presence (online/offline)?"** Heartbeats from the connection, with a timeout. Broadcast presence lazily, only to people currently viewing that contact, or it becomes most of your traffic.
3. **"Delivered and read receipts?"** Just more small messages in the conversation stream, deduplicated the same way.
4. **"End-to-end encryption?"** The server stores and routes ciphertext. It changes search and multi-device sync, so mention the trade-off.
5. **"Search my chat history?"** An inverted index of each user's conversations ([chapter 22](../22-search-inverted-index/)): every word maps to the sorted IDs of the messages containing it, and a query intersects those lists starting from the shortest. In the chapter 22 demo, a query with a rare word checked 405 index entries instead of reading 50,000 documents. With end-to-end encryption, the server can't build this index; search runs on the device instead.
6. **"Photos and videos?"** Upload to object storage, then serve through a CDN ([chapter 21](../21-cdn-edge-caching/)). A sent photo never changes, so give it a content-based URL and a long cache lifetime. In the chapter 21 demo, even a 60-second lifetime cut origin requests from 50,000 to 10,565.

## 7. Red flags interviewers notice

- Polling for new messages instead of persistent connections.
- No ordering strategy, or global ordering across all chats.
- Sharding messages by time.
- No idempotency for resent messages from flaky networks.
