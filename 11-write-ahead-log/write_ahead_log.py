"""A key-value store that survives crashes, using a write-ahead log (WAL) and checkpoints.

Memory is fast but forgotten on a crash. Disk survives, but rewriting a big data file on every
change is slow, and a crash in the middle of a rewrite leaves it half old, half new. A
*write-ahead log* solves both: before changing anything, append a small record describing the
change to the end of a log file and force it to disk. After a crash, replay the log.

Reading order:
    1. WriteAheadLog  - append records (length + checksums + JSON), read back the valid prefix.
    2. KeyValueStore  - log first, then apply; recover on start-up; checkpoint to keep the log
                        short.

Terms used below:
    fsync       - ask the OS to push data all the way to the disk. Without it, "written" data
                  may only be sitting in an OS memory buffer when the power goes.
    torn write  - a crash in the middle of appending, leaving half a record at the end.
    checksum    - a number computed from the bytes (CRC32 here). Any change to the bytes almost
                  certainly changes it, so a damaged record can't pass as valid.
    checkpoint  - save the full state as a snapshot, then empty the log.
"""

from __future__ import annotations

import json
import os
import struct
import zlib
from pathlib import Path

# payload length, CRC32 of that length, CRC32 of the payload: 12 bytes, big-endian.
# The length gets its own checksum because recovery trusts it to find where the record ends.
HEADER = struct.Struct(">III")
LENGTH = struct.Struct(">I")


def fsync_directory(directory: Path) -> None:
    """Make a rename or new file in `directory` survive a power cut. A file's NAME lives in
    its directory, so fsync on the file doesn't cover it (Linux fsync(2))."""
    if os.name == "nt":
        return  # Windows can't open a directory as a file
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


class CorruptLogError(RuntimeError):
    """Damage in the middle of the log, or in the snapshot. Not a torn write: refuse to guess,
    ask a human."""


class LogFailedError(RuntimeError):
    """An earlier append failed, so nobody knows what is on the disk. Reopen the store."""


class WriteAheadLog:
    def __init__(self, path: Path, sync: bool = True) -> None:
        self.path = path
        self.sync = sync
        self._file = open(path, "ab")  # append-only: we never rewrite old bytes
        self._append_failed = False

    def check_usable(self) -> None:
        if self._append_failed:
            raise LogFailedError(f"{self.path}: an earlier write failed; reopen the store")

    def append(self, record: dict[str, str]) -> None:
        self.check_usable()
        # sort_keys + fixed separators: the same record always encodes to the same bytes.
        payload = json.dumps(record, sort_keys=True, separators=(",", ":")).encode("utf-8")
        length = len(payload)
        header = HEADER.pack(length, zlib.crc32(LENGTH.pack(length)), zlib.crc32(payload))
        # Assume failure until the disk confirms. If a step below raises, the record may be on
        # disk, half on disk or missing. Writing more after it could bury half a record, and a
        # second fsync can report success for data the OS has already dropped. Only recovery,
        # which reads the file again, can tell what survived.
        self._append_failed = True
        self._file.write(header + payload)
        self._file.flush()  # Python's buffer -> the OS
        if self.sync:
            os.fsync(self._file.fileno())  # the OS -> the disk. Only now is it durable.
        self._append_failed = False

    def close(self) -> None:
        self._file.close()

    @staticmethod
    def read_valid(path: Path) -> tuple[list[dict[str, str]], int, bool]:
        """(valid records from the start, bytes they span, whether any damage is at the tail).

        A crash mid-append can only damage the LAST record, so damage that reaches the end of
        the file is a torn write and safe to cut off. A bad record with more data after it is
        something else (a bad disk, a bug) and must not be "fixed" by deleting what follows.
        """
        data = path.read_bytes() if path.exists() else b""
        records, offset = [], 0
        while offset < len(data):
            if offset + HEADER.size > len(data):
                return records, offset, True  # torn in the middle of a header
            length, length_check, checksum = HEADER.unpack_from(data, offset)
            if zlib.crc32(LENGTH.pack(length)) != length_check:
                # A damaged length would send us to the wrong place, maybe past the end of the
                # file, where it would look exactly like a torn write. A crash can cut bytes
                # off, or leave zeros where data never arrived (the file's new size reached the
                # disk first). It doesn't change bytes already written. So this is corruption
                # unless nothing, or nothing but zeros, follows.
                nothing_follows = offset + HEADER.size == len(data)
                return records, offset, nothing_follows or not any(data[offset:])
            end = offset + HEADER.size + length
            if end > len(data):
                return records, offset, True  # torn in the middle of the payload
            if zlib.crc32(data[offset + HEADER.size:end]) != checksum:
                return records, offset, end == len(data)  # last record: torn; else: corrupt
            records.append(json.loads(data[offset + HEADER.size:end]))
            offset = end
        return records, offset, True


class KeyValueStore:
    def __init__(self, directory: Path, sync: bool = True) -> None:
        self.directory = directory
        self.sync = sync
        self.snapshot_path = directory / "snapshot.json"
        self.wal_path = directory / "wal.log"
        self.data: dict[str, str] = {}
        self.replayed = 0  # records replayed during the last recovery
        self.discarded_bytes = 0  # junk cut off the end of the log during recovery
        self._recover()
        self._wal = WriteAheadLog(self.wal_path, sync)
        if sync:
            fsync_directory(directory)  # the log may be a new file: make its name durable too

    def _recover(self) -> None:
        if self.snapshot_path.exists():
            self.data = self._load_snapshot()
        records, valid_bytes, damage_at_tail = WriteAheadLog.read_valid(self.wal_path)
        if not damage_at_tail:
            raise CorruptLogError(f"{self.wal_path}: bad record at byte {valid_bytes} with more "
                                  "data after it; refusing to discard it")
        if self.wal_path.exists() and self.wal_path.stat().st_size > valid_bytes:
            self.discarded_bytes = self.wal_path.stat().st_size - valid_bytes
            # Cut the bad tail off, or new records would be appended after the junk and
            # never be read again.
            with open(self.wal_path, "r+b") as wal:
                wal.truncate(valid_bytes)
        for record in records:
            self._apply(record)
        self.replayed = len(records)

    def _load_snapshot(self) -> dict[str, str]:
        raw = self.snapshot_path.read_bytes()
        if raw.startswith(b"{"):
            return json.loads(raw)  # saved before snapshots had a checksum: nothing to check
        checksum, _, body = raw.partition(b"\n")
        if checksum != b"%08x" % zlib.crc32(body):
            # The log was emptied after this snapshot, so there is no second copy to fall back on.
            raise CorruptLogError(f"{self.snapshot_path}: checksum doesn't match; refusing to "
                                  "load a damaged snapshot")
        return json.loads(body)

    def _apply(self, record: dict[str, str]) -> None:
        if record["op"] == "set":
            self.data[record["key"]] = record["value"]
        else:
            self.data.pop(record["key"], None)

    def set(self, key: str, value: str) -> None:
        record = {"op": "set", "key": key, "value": value}
        self._wal.append(record)  # FIRST make it durable ...
        self._apply(record)  # ... THEN change memory. The other order can lose acked writes.

    def delete(self, key: str) -> None:
        record = {"op": "delete", "key": key}
        self._wal.append(record)
        self._apply(record)

    def checkpoint(self) -> None:
        """Write the whole state to a snapshot, then start an empty log."""
        self._wal.check_usable()
        temporary = self.snapshot_path.with_suffix(".tmp")
        body = json.dumps(self.data, sort_keys=True).encode("utf-8")
        with open(temporary, "wb") as snapshot:
            snapshot.write(b"%08x\n" % zlib.crc32(body) + body)  # line 1: checksum of the rest
            snapshot.flush()
            if self.sync:
                os.fsync(snapshot.fileno())
        # os.replace is atomic: a reader sees the old snapshot or the new one, never half.
        os.replace(temporary, self.snapshot_path)
        if self.sync:  # the rename must be durable BEFORE the log is emptied, or a power cut
            fsync_directory(self.directory)  # could keep the empty log but lose the new snapshot
        # A crash right here leaves a new snapshot AND the old log. Replaying the log on top is
        # harmless, because set and delete give the same result if applied twice.
        self._wal.close()
        open(self.wal_path, "wb").close()
        self._wal = WriteAheadLog(self.wal_path, self.sync)

    def close(self) -> None:
        self._wal.close()
