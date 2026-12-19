"""Tests for write_ahead_log.py. Each test gets its own temporary folder."""

from __future__ import annotations

import json
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import write_ahead_log
from write_ahead_log import CorruptLogError, KeyValueStore, LogFailedError, WriteAheadLog


class StoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.wal = self.dir / "wal.log"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def reopen(self, store: KeyValueStore) -> KeyValueStore:
        store.close()
        return KeyValueStore(self.dir, sync=False)

    def test_writes_survive_a_restart(self) -> None:
        store = KeyValueStore(self.dir, sync=False)
        store.set("a", "1")
        store.set("b", "2")
        store.delete("a")
        store = self.reopen(store)
        self.assertEqual(store.data, {"b": "2"})
        store.close()

    def test_the_log_is_written_before_memory_changes(self) -> None:
        store = KeyValueStore(self.dir, sync=False)
        store.set("a", "1")
        records, _, _ = WriteAheadLog.read_valid(self.wal)
        self.assertEqual(records, [{"key": "a", "op": "set", "value": "1"}])
        store.close()

    def test_a_torn_tail_is_cut_off_and_new_writes_still_land(self) -> None:
        store = KeyValueStore(self.dir, sync=False)
        store.set("a", "1")
        store.set("b", "2")
        store.close()
        self.wal.write_bytes(self.wal.read_bytes()[:-5])  # half of record 2 is missing
        store = KeyValueStore(self.dir, sync=False)
        self.assertEqual(store.data, {"a": "1"})
        self.assertGreater(store.discarded_bytes, 0)
        store.set("c", "3")  # must be readable after restart, not hidden behind junk
        store = self.reopen(store)
        self.assertEqual(store.data, {"a": "1", "c": "3"})
        store.close()

    def test_a_torn_header_is_also_handled(self) -> None:
        store = KeyValueStore(self.dir, sync=False)
        store.set("a", "1")
        store.close()
        with open(self.wal, "ab") as file:
            file.write(b"\x00\x00")  # 2 of 12 header bytes
        store = KeyValueStore(self.dir, sync=False)
        self.assertEqual((store.data, store.discarded_bytes), ({"a": "1"}, 2))
        store.close()

    def test_zeros_after_a_power_cut_are_a_torn_write(self) -> None:
        # Regression for #198: the file's new size reached the disk, its data didn't.
        for zeros in (12, 64, 5000):
            with self.subTest(zeros=zeros):
                store = KeyValueStore(self.dir, sync=False)
                store.set("a", "1")
                store.close()
                with open(self.wal, "ab") as file:
                    file.write(bytes(zeros))
                store = KeyValueStore(self.dir, sync=False)
                self.assertEqual((store.data, store.discarded_bytes), ({"a": "1"}, zeros))
                store.close()

    def test_zeros_with_a_record_after_them_are_corruption(self) -> None:
        store = KeyValueStore(self.dir, sync=False)
        store.set("a", "1")
        store.close()
        record = self.wal.read_bytes()
        self.wal.write_bytes(record + bytes(64) + record)
        with self.assertRaises(CorruptLogError):
            KeyValueStore(self.dir, sync=False)
        self.assertEqual(self.wal.read_bytes(), record + bytes(64) + record)

    def test_after_a_failed_fsync_the_store_refuses_writes_until_reopened(self) -> None:
        # Regression for #196: the caller was told "k = new" failed, and later writes went on
        # as normal, but the record was in the file and came back after a restart.
        store = KeyValueStore(self.dir, sync=True)
        store.set("k", "old")
        with mock.patch.object(write_ahead_log.os, "fsync", side_effect=OSError("disk error")):
            with self.assertRaises(OSError):
                store.set("k", "new")
        for write in (lambda: store.set("other", "x"), lambda: store.delete("k"),
                      store.checkpoint):
            with self.assertRaises(LogFailedError):
                write()
        self.assertEqual(store.data, {"k": "old"})
        store = self.reopen(store)
        self.assertIn(store.data, ({"k": "old"}, {"k": "new"}))  # its outcome was never known
        store.set("other", "x")
        self.assertEqual(self.reopen(store).data["other"], "x")

    def test_damage_in_the_middle_refuses_to_start_and_deletes_nothing(self) -> None:
        store = KeyValueStore(self.dir, sync=False)
        for n in range(3):
            store.set(f"k{n}", "v")
        store.close()
        raw = bytearray(self.wal.read_bytes())
        raw[12] ^= 0xFF  # inside record 1's payload
        self.wal.write_bytes(bytes(raw))
        with self.assertRaises(CorruptLogError):
            KeyValueStore(self.dir, sync=False)
        self.assertEqual(self.wal.read_bytes(), bytes(raw))

    def test_a_damaged_length_in_the_middle_is_corruption_not_a_torn_write(self) -> None:
        # Regression for issue #4: a length pointing past the end of the file used to look
        # like a torn write, and recovery deleted every good record after it.
        store = KeyValueStore(self.dir, sync=False)
        for n in range(8):
            store.set(f"k{n}", f"v{n}")
        store.close()
        raw = bytearray(self.wal.read_bytes())
        record = len(raw) // 8  # all 8 records have the same size
        raw[2 * record] ^= 0x01  # top byte of record 3's length: now claims about 16 MB
        self.wal.write_bytes(bytes(raw))
        with self.assertRaises(CorruptLogError):
            KeyValueStore(self.dir, sync=False)
        self.assertEqual(self.wal.read_bytes(), bytes(raw))

    def test_one_damaged_byte_anywhere_never_silently_loses_more_than_the_last_record(
            self) -> None:
        store = KeyValueStore(self.dir, sync=False)
        for n in range(4):
            store.set(f"k{n}", f"v{n}")
        store.close()
        clean = self.wal.read_bytes()
        for position in range(len(clean)):
            with self.subTest(position=position):
                raw = bytearray(clean)
                raw[position] ^= 0x01
                self.wal.write_bytes(bytes(raw))
                try:
                    store = KeyValueStore(self.dir, sync=False)
                except CorruptLogError:
                    continue  # refusing to start is always safe
                store.close()
                # Only the last record may be cut off: it may be a torn write.
                self.assertEqual({k: store.data[k] for k in ("k0", "k1", "k2")},
                                 {"k0": "v0", "k1": "v1", "k2": "v2"})

    def test_checkpoint_empties_the_log_and_keeps_the_data(self) -> None:
        store = KeyValueStore(self.dir, sync=False)
        for n in range(100):
            store.set(f"k{n % 10}", str(n))
        store.checkpoint()
        self.assertEqual(self.wal.stat().st_size, 0)
        store = self.reopen(store)
        self.assertEqual(store.replayed, 0)
        self.assertEqual(store.data["k9"], "99")
        store.close()

    def test_one_damaged_byte_anywhere_in_the_snapshot_is_refused(self) -> None:
        # Regression for #197: the log is empty by now, so this is the only copy of the data.
        store = KeyValueStore(self.dir, sync=False)
        store.set("balance", "100")
        store.checkpoint()
        store.close()
        snapshot = self.dir / "snapshot.json"
        clean = snapshot.read_bytes()
        for position in range(len(clean)):
            with self.subTest(position=position):
                raw = bytearray(clean)
                raw[position] ^= 0x01
                snapshot.write_bytes(bytes(raw))
                with self.assertRaises(CorruptLogError):
                    KeyValueStore(self.dir, sync=False)

    def test_checkpoint_makes_the_rename_durable_before_emptying_the_log(self) -> None:
        # The other order has a crash window with the old snapshot and an empty log: data loss.
        store = KeyValueStore(self.dir, sync=True)
        store.set("a", "1")
        log_size_at_sync = []
        with mock.patch.object(write_ahead_log, "fsync_directory",
                               lambda _: log_size_at_sync.append(self.wal.stat().st_size)):
            store.checkpoint()
        store.close()
        self.assertEqual(len(log_size_at_sync), 1)
        self.assertGreater(log_size_at_sync[0], 0)  # the log still held the write when synced
        self.assertEqual(self.wal.stat().st_size, 0)

    def test_a_crash_at_the_snapshot_swap_loses_nothing(self) -> None:
        # The swap must come before the log is emptied. Emptying it first, then crashing at
        # the swap, leaves the OLD snapshot and an empty log: "b" would be gone.
        store = KeyValueStore(self.dir, sync=False)
        store.set("a", "1")
        store.checkpoint()
        store.set("b", "2")
        with mock.patch.object(write_ahead_log.os, "replace", side_effect=OSError("crash")):
            with self.assertRaises(OSError):
                store.checkpoint()
        self.assertEqual(self.reopen(store).data, {"a": "1", "b": "2"})

    def test_fsync_directory_runs_on_a_real_folder(self) -> None:
        write_ahead_log.fsync_directory(self.dir)  # must not raise on Linux, macOS or Windows

    def test_replaying_an_old_log_over_a_new_snapshot_is_harmless(self) -> None:
        # The crash window inside checkpoint(): snapshot written, log not yet emptied.
        store = KeyValueStore(self.dir, sync=False)
        store.set("a", "1")
        store.delete("b")
        store.set("a", "2")
        store.close()
        (self.dir / "snapshot.json").write_text(json.dumps({"a": "2"}), encoding="utf-8")
        store = KeyValueStore(self.dir, sync=False)
        self.assertEqual(store.data, {"a": "2"})
        store.close()

    def test_an_empty_folder_starts_empty(self) -> None:
        store = KeyValueStore(self.dir, sync=False)
        self.assertEqual((store.data, store.replayed), ({}, 0))
        store.close()


# ---- a real crash: kill a writer process at a random moment, then recover ----

HERE = Path(__file__).resolve().parent
# The writer announces each operation before doing it ("do set k3 17") and acknowledges it
# after the store returns ("ok"), so the test knows exactly what it did, and how far it got.
WRITER = """
import random, sys
from pathlib import Path
from write_ahead_log import KeyValueStore
store = KeyValueStore(Path(sys.argv[1]), sync=False)
rng = random.Random(int(sys.argv[2]))
for i in range(10**9):
    key = f"k{rng.randrange(50)}"
    op = "delete" if rng.random() < 0.1 else "set"
    print("do", op, key, i, flush=True)
    store.set(key, str(i)) if op == "set" else store.delete(key)
    if i % 5 == 4:
        store.checkpoint()  # often, so some kills land in the middle of one
    print("ok", flush=True)
"""


def replay(operations: list[list[str]]) -> dict[str, str]:
    """The state the store must hold after these announced operations."""
    data: dict[str, str] = {}
    for op, key, value in operations:
        if op == "set":
            data[key] = value
        else:
            data.pop(key, None)
    return data


class RealCrashTest(unittest.TestCase):
    """A separate process is killed (SIGKILL on Linux and macOS, TerminateProcess on Windows)
    wherever it happens to be: mid-append, mid-checkpoint, between the two. This tests a process
    crash, not a power cut: the OS still holds every byte the process handed it, so fsync plays
    no part here, and the writer skips it to run faster."""

    def kill_writer(self, folder: str, seed: int, after: int) -> tuple[list[list[str]], int]:
        """Kill a writer once `after` writes are acknowledged: (operations announced, acks)."""
        child = subprocess.Popen([sys.executable, "-c", WRITER, folder, str(seed)], cwd=HERE,
                                 stdout=subprocess.PIPE, text=True)
        assert child.stdout is not None
        lines = []
        for line in child.stdout:
            lines.append(line)
            if line == "ok\n" and lines.count("ok\n") == after:
                break
        child.kill()
        lines += child.stdout.read().splitlines(keepends=True)  # printed before the kill
        child.stdout.close()
        child.wait()
        complete = [line.split() for line in lines if line.endswith("\n")]  # not a cut-off one
        announced = [words[1:] for words in complete if words[0] == "do"]
        acked = sum(words == ["ok"] for words in complete)
        self.assertGreaterEqual(acked, after, "the writer stopped before it was killed")
        return announced, acked

    def test_killing_the_writer_never_loses_an_acknowledged_write(self) -> None:
        rng = random.Random(11)
        for attempt in range(12):
            with self.subTest(attempt=attempt), tempfile.TemporaryDirectory() as folder:
                announced, acked = self.kill_writer(folder, attempt, rng.randint(1, 150))
                store = KeyValueStore(Path(folder), sync=False)  # recovery must not raise
                store.close()
                # Every acknowledged write is there, in order, and nothing was invented. The
                # write after them may be there too: it can reach the log before its "ok".
                allowed = [replay(announced[:acked]), replay(announced[:acked + 1])]
                self.assertIn(store.data, allowed)


if __name__ == "__main__":
    unittest.main()
