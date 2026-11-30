"""Append-only durable volume, replay, positional reads, and tombstones.

Linux/POSIX: os.pread, atomic rename, fsync and flock. One process per volume.
"""
import fcntl
import os
import re
import struct
import threading
import zlib
from pathlib import Path

from .index import IndexEntry, MemoryIndex, ObjectKey
from .metrics import StoreMetrics

MAGIC = b"HST1"
SUPERBLOCK = b"HAYSTACK\x01" + b"\x00" * 7  # 16 bytes, format version 1.
# magic, operation, variant, ID length, photo length; followed by ID, bytes, CRC.
HEADER = struct.Struct(">4sBBHI")
CHECKSUM = struct.Struct(">I")
PUT, DELETE = 1, 2
VARIANTS = {"full": 1, "thumb": 2}
VARIANT_NAMES = {v: k for k, v in VARIANTS.items()}
MAX_ID = 128
MAX_PHOTO = 16 * 1024 * 1024
ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")

class VolumeError(Exception): pass
class InvalidObject(VolumeError): pass
class MissingObject(VolumeError): pass
class Conflict(VolumeError): pass
class CorruptVolume(VolumeError): pass
class Unavailable(VolumeError): pass

def validate_key(key: ObjectKey):
    if not ID_PATTERN.fullmatch(key.photo_id) or key.variant not in VARIANTS:
        raise InvalidObject("ID must be 1-128 ASCII alphanumeric/_/-; variant full or thumb")

def encode_record(key: ObjectKey, operation: int, data: bytes = b"") -> bytes:
    validate_key(key)
    if operation not in (PUT, DELETE) or (operation == DELETE and data):
        raise InvalidObject("Invalid record operation")
    if len(data) > MAX_PHOTO or (operation == PUT and not data):
        raise InvalidObject("Photo bytes must be nonempty and at most 16 MiB")
    identity = key.photo_id.encode("ascii")
    header = HEADER.pack(MAGIC, operation, VARIANTS[key.variant], len(identity), len(data))
    content = header + identity + data
    return content + CHECKSUM.pack(zlib.crc32(content))

def parse_header(header: bytes):
    if len(header) != HEADER.size:
        raise CorruptVolume("Incomplete header")
    magic, op, variant, id_len, size = HEADER.unpack(header)
    if (magic != MAGIC or op not in (PUT, DELETE) or variant not in VARIANT_NAMES
        or not 1 <= id_len <= MAX_ID or size > MAX_PHOTO
        or (op == PUT and size == 0) or (op == DELETE and size != 0)):
        raise CorruptVolume("Invalid record header")
    return op, variant, id_len, size

def decode_record(record: bytes):
    op, variant, id_len, size = parse_header(record[:HEADER.size])
    if len(record) != HEADER.size + id_len + size + CHECKSUM.size:
        raise CorruptVolume("Incorrect record length")
    if zlib.crc32(record[:-CHECKSUM.size]) != CHECKSUM.unpack(record[-CHECKSUM.size:])[0]:
        raise CorruptVolume("Record checksum mismatch")
    start = HEADER.size
    try:
        key = ObjectKey(record[start:start + id_len].decode("ascii"), VARIANT_NAMES[variant])
        validate_key(key)
    except (UnicodeError, InvalidObject) as exc:
        raise CorruptVolume("Invalid record ID") from exc
    return key, op, record[start + id_len:-CHECKSUM.size]

def write_all(fd: int, data: bytes):
    view = memoryview(data)
    while view:
        n = os.write(fd, view)
        if n <= 0:
            raise OSError("Short write")
        view = view[n:]

def read_exact(fd: int, length: int, offset: int, count=None) -> bytes:
    # Usually one pread; handle short reads correctly rather than assuming.
    chunks = []
    total = 0
    while total < length:
        if count is not None:
            count[0] += 1
        data = os.pread(fd, length - total, offset + total)
        if not data:
            raise CorruptVolume("Unexpected end of volume")
        chunks.append(data)
        total += len(data)
    return b"".join(chunks)

def sync_directory(path: Path):
    fd = os.open(str(path), os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)

class Volume:
    def __init__(self, data_dir: str | Path):
        self.directory = Path(data_dir)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / "volume.dat"
        self._lock = threading.RLock()
        self.metrics = StoreMetrics()
        self.index = MemoryIndex()
        self._fd = None
        self._lock_fd = None
        self._healthy = False
        try:
            # Separate lock file stays stable when compaction replaces volume.dat.
            self._lock_fd = os.open(self.directory / "volume.lock", os.O_CREAT | os.O_RDWR, 0o600)
            fcntl.flock(self._lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
            if os.fstat(self._fd).st_size == 0:
                write_all(self._fd, SUPERBLOCK)
                os.fsync(self._fd)
                sync_directory(self.directory)
            self._rebuild()
            # An interrupted compaction may leave a temporary copy. The live
            # file is authoritative; only remove the temp after successful replay.
            stale = self.directory / "volume.compact.tmp"
            if stale.exists():
                stale.unlink()
                sync_directory(self.directory)
            self._healthy = True
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        with self._lock:
            self._healthy = False
            if self._fd is not None:
                os.close(self._fd)
                self._fd = None
            if self._lock_fd is not None:
                os.close(self._lock_fd)
                self._lock_fd = None

    def healthy(self) -> bool:
        with self._lock:
            return self._healthy

    def _ensure_healthy(self):
        if not self._healthy:
            raise Unavailable("Volume requires recovery/restart")

    def _rebuild(self):
        """Replay valid records. Only a structurally torn final append is truncated."""
        fd = self._fd
        end = os.fstat(fd).st_size
        if end < len(SUPERBLOCK) or read_exact(fd, len(SUPERBLOCK), 0) != SUPERBLOCK:
            raise CorruptVolume("Invalid superblock")
        offset = len(SUPERBLOCK)
        while offset < end:
            remaining = end - offset
            if remaining < HEADER.size:
                partial = read_exact(fd, remaining, offset)
                if not (MAGIC.startswith(partial) if remaining < len(MAGIC) else partial.startswith(MAGIC)):
                    raise CorruptVolume("Invalid trailing record prefix")
                self._truncate_tail(offset)
                break
            header = read_exact(fd, HEADER.size, offset)
            op, _, id_len, size = parse_header(header)
            length = HEADER.size + id_len + size + CHECKSUM.size
            if length > remaining:
                self._truncate_tail(offset)
                break
            key, op, _ = decode_record(read_exact(fd, length, offset))
            previous = self.index.get(key)
            if previous and previous.deleted and op == PUT:
                raise CorruptVolume("PUT after durable tombstone")
            self.index.set(key, IndexEntry(offset, length, size, op == DELETE))
            offset += length

    def _truncate_tail(self, offset: int):
        os.ftruncate(self._fd, offset)
        os.fsync(self._fd)

    def _append(self, key: ObjectKey, op: int, data: bytes):
        record = encode_record(key, op, data)
        try:
            offset = os.lseek(self._fd, 0, os.SEEK_END)
            write_all(self._fd, record)
            # No durable acknowledgement or index publication before fsync.
            os.fsync(self._fd)
            self.index.set(key, IndexEntry(offset, len(record), len(data), op == DELETE))
        except BaseException:
            # A failed write/fsync may have left an incomplete tail. Fail closed.
            self._healthy = False
            raise

    def put(self, key: ObjectKey, data: bytes) -> bool:
        """True = newly created. False = same bytes already durable (retry)."""
        validate_key(key)
        if not data or len(data) > MAX_PHOTO:
            raise InvalidObject("Invalid image size")
        with self._lock:
            self._ensure_healthy()
            current = self.index.get(key)
            if current:
                if current.deleted:
                    raise Conflict("Deleted IDs must never be reused")
                try:
                    old_key, op, old_data = decode_record(read_exact(
                        self._fd, current.record_length, current.offset))
                    if old_key != key or op != PUT:
                        raise CorruptVolume("Index and record disagree")
                except (OSError, CorruptVolume):
                    self._healthy = False
                    raise
                if old_data == data:
                    return False
                raise Conflict("Immutable object already exists with different bytes")
            self._append(key, PUT, data)
            return True

    def get(self, key: ObjectKey) -> bytes:
        """Snapshot an immutable record and duplicate fd, then read outside lock."""
        validate_key(key)
        ops = [0]
        result, returned = "errors", 0
        read_fd = None
        try:
            with self._lock:
                self._ensure_healthy()
                entry = self.index.get(key)
                if entry is None or entry.deleted:
                    result = "not_found"
                    raise MissingObject("Object not found")
                # A compaction may swap/close our original fd; dup pins old inode.
                read_fd = os.dup(self._fd)
            raw = read_exact(read_fd, entry.record_length, entry.offset, ops)
            actual_key, op, data = decode_record(raw)
            if actual_key != key or op != PUT or len(data) != entry.size:
                raise CorruptVolume("Index and record disagree")
            result, returned = "success", len(data)
            return data
        except (OSError, CorruptVolume):
            with self._lock:
                self._healthy = False
            raise
        finally:
            if read_fd is not None:
                os.close(read_fd)
            self.metrics.record_read(result, ops[0], returned)

    def delete(self, key: ObjectKey) -> bool:
        """Persist a tombstone even if this replica never received the object."""
        validate_key(key)
        with self._lock:
            self._ensure_healthy()
            entry = self.index.get(key)
            if entry and entry.deleted:
                return False
            self._append(key, DELETE, b"")
            return True

    def compact(self):
        from .compaction import compact_volume
        return compact_volume(self)
