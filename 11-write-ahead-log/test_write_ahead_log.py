"""Tests for write_ahead_log.py. Each test gets its own temporary folder."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import write_ahead_log
from write_ahead_log import CorruptLogError, KeyValueStore, WriteAheadLog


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


if __name__ == "__main__":
    unittest.main()
