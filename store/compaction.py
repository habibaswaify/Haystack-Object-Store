"""Copy latest live records and tombstones into a smaller durable file."""
import os
from .index import MemoryIndex, IndexEntry
from .volume import (
    SUPERBLOCK, PUT, DELETE, read_exact, decode_record, write_all,
    sync_directory, CorruptVolume,
)

def compact_volume(volume) -> dict:
    # Writers/deletes and new reader snapshots wait during this maintenance.
    # Existing readers can finish using the duplicate old file descriptor.
    with volume._lock:
        volume._ensure_healthy()
        before = os.fstat(volume._fd).st_size
        tmp = volume.directory / "volume.compact.tmp"
        new_fd = None
        replaced = False
        try:
            new_fd = os.open(tmp, os.O_CREAT | os.O_TRUNC | os.O_RDWR, 0o600)
            write_all(new_fd, SUPERBLOCK)
            new_index = MemoryIndex()
            offset = len(SUPERBLOCK)
            for key, entry in volume.index.items():
                raw = read_exact(volume._fd, entry.record_length, entry.offset)
                actual_key, op, data = decode_record(raw)
                if actual_key != key or (op == DELETE) != entry.deleted or len(data) != entry.size:
                    raise CorruptVolume("Index and record disagree during compaction")
                # KEEP tombstones, otherwise a delayed PUT could resurrect a photo.
                write_all(new_fd, raw)
                new_index.set(key, IndexEntry(offset, len(raw), len(data), op == DELETE))
                offset += len(raw)
            os.fsync(new_fd)
            os.replace(tmp, volume.path)
            replaced = True
            # Persist rename before accepting future successful writes.
            sync_directory(volume.directory)
            old_fd = volume._fd
            volume._fd = new_fd
            new_fd = None
            volume.index = new_index
            os.close(old_fd)
            after = offset
            volume.metrics.record_compaction(before - after)
            return {"before_bytes": before, "after_bytes": after,
                    "reclaimed_bytes": before - after, "indexed_objects": len(new_index)}
        except BaseException as exc:
            # If rename occurred but directory fsync failed, recovery must decide.
            if replaced or isinstance(exc, CorruptVolume):
                volume._healthy = False
            raise
        finally:
            if new_fd is not None:
                os.close(new_fd)
            if not replaced:
                tmp.unlink(missing_ok=True)
