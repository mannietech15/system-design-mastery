# 11 · Write-Ahead Log

> Make every acknowledged write survive a crash: write it to an append-only log first, and replay the log on restart.

![Write path, log layout and recovery](../assets/11-write-ahead-log.svg)

## The problem

Your service keeps account balances in memory for speed. It tells a customer "payment received", and then the machine loses power. On restart, memory is empty. Either the payment is gone, or, if you were halfway through rewriting a data file, the file is now half old and half new and nothing is consistent.

You need a rule that makes "I told the customer it's done" and "it survives a crash" the same thing, without rewriting large data files on every change.

## How it works

**Write ahead.** Before changing anything, append a small record describing the change (`set a=1`) to the end of a **log** file, and force it to disk with **fsync**. Only then update memory, and only then reply "done". After a crash, read the log from the start and **replay** every record. Memory ends up exactly as it was.

Appending is cheap: it's a sequential write to the end of one file, with no seeking around and no rewriting of old data. That's why this works even for busy databases.

**fsync matters.** "Written" usually means "handed to the operating system", which may keep it in memory for seconds. fsync asks the OS to push it to the disk itself. Skip it, and a power cut can lose writes you already acknowledged.

**Torn writes.** A crash can land *in the middle* of appending a record, leaving half a record at the end of the file. So every record carries its **length** and a **checksum** (CRC32). On recovery, a record that's cut short or fails its checksum *at the very end* is a torn write. It was never fully written, so it was never acknowledged, and it's safe to cut off.

**The length needs its own checksum.** Recovery trusts the length to find where each record ends. If one damaged bit makes a length in the *middle* of the log point past the end of the file, that record looks exactly like a torn write, and recovery would cut off every good record after it. So the length carries a second CRC32. A length that fails it is damage, not a crash: a crash cuts bytes off the end, it doesn't change bytes already written. There's one exception. After a power cut, the file can have its new size while the data never arrived, which leaves zeros at the end. So a bad record with nothing but zeros after it is also a torn write.

**Corruption is different.** A bad record with valid records *after* it can't be a torn write, because a crash only damages the last thing being written. That means a bad disk, a bug, or something editing the file. The safe response is to **stop and ask a human**, not to "repair" the log by deleting everything after the damage.

**Checkpoints.** The log grows forever, and recovery time grows with it. Periodically, write the whole current state to a **snapshot** file and start an empty log. Recovery then loads the snapshot and replays only the short log. The snapshot has a checksum too: once the log is empty, it's the only copy of the data, so loading a damaged one silently would be the worst outcome.

## The code

All in [write_ahead_log.py](write_ahead_log.py):

- [`append`](write_ahead_log.py#L68-L83): `[length][crc32 of length][crc32 of json][json]`, then `flush` (Python's buffer to the OS), then `fsync` (the OS to the disk). If any step fails, nobody knows what reached the disk, so [`check_usable`](write_ahead_log.py#L64-L66) refuses every later write until the store is reopened and recovery has read the file again.
- [`read_valid`](write_ahead_log.py#L89-L117): walks records until the first bad one, and reports *where* the damage is. Damage that reaches the end of the file, or has only zeros after it, is a torn write; anything else is corruption. It checks the length's checksum before trusting the length.
- [`_recover`](write_ahead_log.py#L134-L149): raises `CorruptLogError` on mid-log damage, and cuts off a torn tail. The cut matters: otherwise new records would be appended *after* the junk and could never be read back. [`_load_snapshot`](write_ahead_log.py#L151-L160) raises the same error if the snapshot's checksum doesn't match.
- [`set`](write_ahead_log.py#L168-L171): log, *then* apply. The comment explains why the other order loses acknowledged writes.
- [`checkpoint`](write_ahead_log.py#L178-L196): writes the snapshot to a temporary file, fsyncs it, and swaps it in with `os.replace`, which is atomic. Then it fsyncs the *directory* ([`fsync_directory`](write_ahead_log.py#L36-L45)) before emptying the log: the rename must be on disk first, or a power cut could keep the empty log and lose the new snapshot. A crash between the swap and emptying the log leaves a new snapshot plus the old log. Replaying `set`/`delete` twice gives the same result, so that window is harmless. A test proves it.

### Crashing it for real

The demo simulates crashes. [`RealCrashTest`](test_write_ahead_log.py#L266-L302) does the real thing: it starts a separate writer process and kills it (`SIGKILL` on Linux and macOS, `TerminateProcess` on Windows) wherever it happens to be, 12 times. The writer announces each write before making it and prints `ok` after the store returns, so after each kill the test knows exactly which writes were acknowledged. Recovery must hold those writes, in order, and nothing else. One more write is allowed: it can reach the log just before its `ok` is printed.

What it proves, and what it can't:

- **It catches the classic bug.** Remove `flush()` from `append` and almost every kill loses acknowledged writes: they were still sitting in Python's buffer when the process died.
- **A kill can't test `fsync`.** When a process dies, the operating system still holds every byte it was handed and writes it out later. Only losing power loses those bytes, so the writer skips `fsync` to run faster. Testing power loss takes a filesystem that can throw away unsynced writes on demand, which is beyond the standard library.
- **Kills almost never leave a torn record,** because each append is a single `write` call. Torn records come from power loss, which is why the other tests damage bytes by hand.
- **Random kills rarely hit a narrow window,** like the moment between swapping in a new snapshot and emptying the log. So [a separate test](test_write_ahead_log.py#L200-L210) crashes exactly there, every time.

## Run it

```bash
python demo.py
python -m unittest
```

The demo is a simulation: the files are real, in a temporary folder deleted afterwards, but the crashes are simulated by dropping the store and damaging bytes the way a crash or a bad disk would. Real output:

![Animated recording of python demo.py](../assets/demos/11-write-ahead-log.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: real files in a temporary folder; crashes are simulated

[1/3] 5 writes and 1 delete, then the process crashes
      recovered: replayed 6 records -> 4 keys, identical to before: True

[2/3] Crash halfway through writing a 7th record (a torn write)
      recovered: replayed 6 records, discarded 30 bytes of half-written junk at the end
      user:6 present: False (it was never fully written, so it was never acknowledged)
      Separately: flip one byte inside record 1 of 7. That's not a torn write:
      there are good records after it. The store refused to start, and the log is still 402 bytes:
      nothing was deleted. (Cutting at the damage would have thrown away 6 good records.)

[3/3] 2,000 writes to 50 keys. Recovery time grows with the log, not the data:
      before checkpoint: log 114,490 bytes, recovery replays 2,000 records
      after checkpoint:  snapshot 1,099 bytes, recovery replays 0 records, 50 keys

RESULT: every acknowledged write survived the crashes; the half-written record was
        cut off, damage mid-log stopped recovery instead of deleting data; and a
        checkpoint cut recovery from 2,000 replayed records to 0.
```
<!-- demo-output:end -->

What to notice:

- **The torn write cost nothing that was promised.** `user:6` was half-written when the "power went out", so it was never acknowledged, and recovery correctly treats it as never having happened.
- **One flipped byte, two possible reactions.** A naive "stop at the first bad record and truncate" recovery would have silently deleted 6 good records after the damage. This store refuses to start instead and leaves the file untouched. That's a production outage instead of silent data loss, and a human can usually do better than either.
- **Recovery time depends on the log, not the data.** 2,000 writes to only 50 keys meant replaying 2,000 records, about 104 KB of log, for a state that fits in a 1 KB snapshot. After the checkpoint, recovery replays nothing.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`DAMAGED_BYTE = -1`**: the bad disk flips the *last* byte of the log instead of a byte in record 1. Does the store refuse to start again?
   <details><summary>Answer</summary>

   <!-- predict: DAMAGED_BYTE = 30  # => DAMAGED_BYTE = -1  # -->
   ```text
   exactly like a torn write: the store started with 6 of 7 records, and the last
   like a torn write and was cut off: user:6, acknowledged, is gone; and a
   ```
   No, it starts, and an acknowledged write is gone. Damage at the very end of the log looks exactly like a crash mid-append, so recovery cuts it off as junk. From the bytes alone, the store can't tell "never finished" from "finished, then damaged". A checksum detects damage; it can't tell you what caused it. This is one reason real databases keep copies on other machines ([chapter 19](../19-database-replication/)): a single disk can't protect you from its own failures.
   </details>

2. **`WRITES, KEYS = 2_000, 2_000`**: every write goes to a different key. How big is the snapshot now, compared with the log?
   <details><summary>Answer</summary>

   <!-- predict: WRITES, KEYS = 2_000, 50  # => WRITES, KEYS = 2_000, 2_000  # -->
   ```text
   before checkpoint: log 117,780 bytes, recovery replays 2,000 records
   after checkpoint:  snapshot 45,789 bytes, recovery replays 0 records, 2,000 keys
   ```
   The snapshot grows from 1,099 bytes to 45,789, because a snapshot holds the *data* and there are now 2,000 keys. The log barely changed: it holds the *history*, 2,000 writes either way. Checkpoints win biggest when the same keys are written over and over (counters, balances, sessions). Recovery still replays 0 records, but now it has to load a bigger snapshot.
   </details>

## Trade-offs

| | fsync every write | Group commit | No fsync |
|---|---|---|---|
| Durability of acknowledged writes | Full | Full | Lost on power failure |
| Write latency | One disk flush per write | Waits briefly to share a flush | Lowest |
| Throughput | Limited by disk flushes per second | Much higher | Highest |

- **Group commit.** fsync is slow, roughly one disk flush each. Batching writes that arrive close together into a single fsync, and acknowledging all of them after it, keeps full durability with far higher throughput. The demo's part 3 turns fsync off entirely just to run quickly.
- **Checkpoint frequency** trades write work (rewriting the snapshot) against recovery time (log length). Real databases checkpoint incrementally instead of rewriting everything at once.
- **Renames aren't fully durable until the directory is synced.** A file's name lives in its directory. On Linux, fsync on the file "does not necessarily ensure that the entry in the directory containing the file has also reached disk"; that needs an fsync on the directory too. The store does this after creating the log and after every checkpoint's rename. Python can't open a directory on Windows, so there the step is skipped.
- **A failed fsync is not something to retry.** On some systems the OS forgets the data that failed to reach the disk, so a second fsync can report success for data that is gone. PostgreSQL crashes on purpose when flushing a data file fails, and recovers from its log. This store stops accepting writes.
- **The log is also a replication stream.** Ship the same records to a replica and let it replay them, and you have a copy that follows the primary. Many databases replicate this way.
- **What this chapter leaves out:** transactions (several changes committed together), log segments (many smaller files instead of one), and torn records that mix real bytes with zeros. etcd checks each disk sector of the last record for that.

## How it's done in production

- **PostgreSQL**'s documentation states the core rule: "changes to data files (where tables and indexes reside) must be written only after those changes have been logged". After a crash, "any changes that have not been applied to the data pages can be redone from the WAL records".
- **SQLite** in WAL mode keeps the original content in the database file and appends changes "into a separate WAL file". Moving them back into the database is called a checkpoint, and by default SQLite runs one automatically when the WAL reaches 1,000 pages.
- **Google's Bigtable** (2006 paper) commits updates to "a commit log that stores redo records", keeps recent updates in an in-memory sorted buffer, and on recovery rebuilds that buffer by applying the updates committed since the last saved point. It uses group commit "to improve the throughput of lots of small mutations".

## Interview angle

1. "How does a database avoid losing committed data in a crash?" Write-ahead logging: append the change to a log and fsync it before acknowledging; replay the log on restart. *Likely follow-up:* why is that faster than writing the data file directly? Appends are sequential and small; data-file updates are random and may rewrite whole pages.
2. "What's a torn write and how do you detect it?" A crash mid-append leaves a partial record. Detect it with a length prefix and a checksum per record, and cut it off: it was never acknowledged. *Likely follow-up:* why does the length need its own checksum? Recovery trusts the length to find where the record ends. A damaged length can send it to the wrong place, even past the end of the file, where corruption would look like a harmless torn write.
3. "Recovery finds a bad checksum in the middle of the log. What should it do?" Not truncate. A crash only damages the end, so mid-log damage means corruption. Stop, alert, and recover from a replica or backup. Truncating silently deletes acknowledged data. *Likely follow-up:* how do you tell a torn write from corruption? A torn write is only ever the last record, with nothing valid after it. Damage with more data after it can't come from a crash.
4. "fsync on every write is too slow. Options?" Group commit (batch several writes per fsync), faster durable storage, or relaxing durability for data that can tolerate loss, documented explicitly. *Likely follow-up:* what does group commit cost? A little latency per write, since each one waits for its batch's fsync. In exchange, many writes share one fsync, so throughput goes up.
5. "Why does recovery get slower over time, and how do you fix it?" The log grows. Checkpoint: snapshot the state and truncate the log, ideally incrementally so writes don't stall. *Likely follow-up:* what if you truncate the log before the snapshot is durable? A crash between the two loses both the log entries and the state they built. Make the snapshot durable first, then truncate.
6. "Is the checkpoint itself crash-safe?" Only if the snapshot is replaced atomically (write a temporary file, fsync, rename) and replaying the old log on top is harmless, which requires idempotent records. Records like "add 10 to the balance" would be applied twice; "set the balance to 110" would not. *Likely follow-up:* is the rename alone enough? Not quite, on Linux: the directory has to be fsynced too, or the new name itself can be lost in a power cut.
7. "How would you use the WAL for replication?" Stream log records to followers, which apply them in order. *Likely follow-up:* when do you acknowledge the client: after the leader's fsync (asynchronous replication, can lose recent writes on failover) or after a follower confirms (synchronous, slower but safer)?
8. "Your disk says the fsync succeeded. Can the data still be lost?" Yes, if the drive has a volatile write cache that doesn't honour flush requests, or if the directory entry wasn't synced. That's why production systems use hardware with power-loss protection and test crash behaviour for real. *Likely follow-up:* how would you test crash behaviour for real? Cut the power or kill the machine during heavy writes, many times, and check after each restart that every acknowledged write survived.

## Red flags

What makes an interviewer mark you down on this topic:

- Acknowledging a write before it's fsynced.
- Updating memory before the log, so a crash loses an acknowledged write.
- Treating any bad record as a torn write and truncating everything after it, including a mid-log record whose damaged length points past the end of the file.
- No checkpoints, so recovery time grows without limit.

## Challenges

Build these yourself in the chapter's code, then run `python challenges.py`. Its tests fail until each challenge works, and pass when you've got it.

1. **A safe increment:** add a counter without breaking crash recovery. *Hint:* log the resulting value with `set`, not the amount added: replaying "set to 7" twice is harmless.
2. **Group commit:** many writes, one fsync. *Hint:* `contextlib.contextmanager`; switch off per-write syncing inside the block and fsync once at the end.

## Go further

- PostgreSQL, [Write-Ahead Logging (WAL)](https://www.postgresql.org/docs/current/wal-intro.html): the rule and crash recovery.
- SQLite, [Write-Ahead Logging](https://www.sqlite.org/wal.html): WAL mode and checkpoints.
- Chang et al., [Bigtable](https://static.googleusercontent.com/media/research.google.com/en//archive/bigtable-osdi06.pdf) (OSDI 2006), §5.3: the commit log, recovery, and group commit.
- Linux man page, [fsync(2)](https://man7.org/linux/man-pages/man2/fsync.2.html): why syncing a file doesn't sync its directory entry.
- PostgreSQL, [`data_sync_retry`](https://www.postgresql.org/docs/current/runtime-config-error-handling.html#GUC-DATA-SYNC-RETRY): why a failed flush can't simply be retried.
- etcd, [decoder.go](https://github.com/etcd-io/etcd/blob/main/server/storage/wal/decoder.go): how a production log tells a torn write from damage (`isTornEntry`).
- Python docs, [`os.fsync`](https://docs.python.org/3/library/os.html#os.fsync) and [`os.replace`](https://docs.python.org/3/library/os.html#os.replace).
