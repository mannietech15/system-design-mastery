"""Demo: crash a key-value store in three different ways and recover it from its log.

SIMULATION: the files are real (in a temporary folder that is deleted afterwards), but the
"crashes" are simulated: we drop the store object without closing it properly, or damage the
log file's bytes the way a crash mid-write or a bad disk sector would. Output is the same on
every run.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from write_ahead_log import CorruptLogError, KeyValueStore, WriteAheadLog

DAMAGED_BYTE = 30  # part 2: which byte of the log a bad disk flips (30 is inside record 1)
WRITES, KEYS = 2_000, 50  # part 3: many writes to few keys, so the log outgrows the data


def crash(store: KeyValueStore) -> None:
    """Simulate a crash: the process dies; nothing in memory survives. (We close the file
    handle only so the operating system lets us reopen it, which matters on Windows.)"""
    store.close()


def main() -> None:
    print("SIMULATION: real files in a temporary folder; crashes are simulated")
    print()
    with tempfile.TemporaryDirectory() as folder:
        directory = Path(folder)

        store = KeyValueStore(directory)
        for n in range(1, 6):
            store.set(f"user:{n}", f"balance={n * 10}")
        store.delete("user:3")
        expected = dict(store.data)
        crash(store)
        store = KeyValueStore(directory)
        print("[1/3] 5 writes and 1 delete, then the process crashes")
        print(f"      recovered: replayed {store.replayed} records -> {len(store.data)} keys, "
              f"identical to before: {store.data == expected}")
        print()

        wal = directory / "wal.log"
        size = wal.stat().st_size
        store.set("user:6", "balance=60")
        torn_at = size + (wal.stat().st_size - size) // 2
        crash(store)
        with open(wal, "r+b") as file:
            file.truncate(torn_at)  # the power went out halfway through the last append
        store = KeyValueStore(directory)
        print("[2/3] Crash halfway through writing a 7th record (a torn write)")
        print(f"      recovered: replayed {store.replayed} records, discarded "
              f"{store.discarded_bytes} bytes of half-written junk at the end")
        print(f"      user:6 present: {'user:6' in store.data} (it was never fully written, "
              "so it was never acknowledged)")
        store.set("user:6", "balance=60")
        crash(store)
        total = len(WriteAheadLog.read_valid(wal)[0])
        raw = bytearray(wal.read_bytes())
        raw[DAMAGED_BYTE] ^= 0xFF  # one damaged byte
        wal.write_bytes(bytes(raw))
        try:
            damaged = KeyValueStore(directory)
            kept = damaged.replayed
            damaged.close()
        except CorruptLogError:
            kept = None
        if kept is None:
            print(f"      Separately: flip one byte inside record 1 of {total}. That's not a torn "
                  "write:")
            print("      there are good records after it. The store refused to start, and the log "
                  f"is still {wal.stat().st_size:,} bytes:")
            print(f"      nothing was deleted. (Cutting at the damage would have thrown away "
                  f"{total - 1} good records.)")
        else:
            where = "the last byte" if DAMAGED_BYTE == -1 else f"byte {DAMAGED_BYTE}"
            print(f"      Separately: flip {where} of the log. The damage reaches the end, so "
                  "it looks")
            print(f"      exactly like a torn write: the store started with {kept} of {total} "
                  "records, and the last")
            print("      record was cut off.")
        print()

        fresh = Path(folder) / "fresh"
        fresh.mkdir()
        store = KeyValueStore(fresh, sync=False)  # skip fsync: thousands of syncs are slow
        for n in range(WRITES):
            store.set(f"counter:{n % KEYS}", str(n))
        log_bytes = (fresh / "wal.log").stat().st_size
        crash(store)
        before = KeyValueStore(fresh, sync=False)
        replay_before = before.replayed
        before.checkpoint()
        snapshot_bytes = (fresh / "snapshot.json").stat().st_size
        crash(before)
        after = KeyValueStore(fresh, sync=False)
        print(f"[3/3] {WRITES:,} writes to {KEYS:,} keys. Recovery time grows with the log, "
              "not the data:")
        print(f"      before checkpoint: log {log_bytes:,} bytes, recovery replays "
              f"{replay_before:,} records")
        print(f"      after checkpoint:  snapshot {snapshot_bytes:,} bytes, recovery replays "
              f"{after.replayed} records, {len(after.data):,} keys")
        after.close()
    print()
    if kept is None:
        print("RESULT: every acknowledged write survived the crashes; the half-written record "
              "was")
        print("        cut off, damage mid-log stopped recovery instead of deleting data; and a")
    else:
        print("RESULT: the crashes lost nothing acknowledged, but the damaged last record looked")
        print("        like a torn write and was cut off: user:6, acknowledged, is gone; and a")
    print(f"        checkpoint cut recovery from {replay_before:,} replayed records to "
          f"{after.replayed}.")

if __name__ == "__main__":
    main()
