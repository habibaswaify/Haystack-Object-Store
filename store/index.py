"""In-memory metadata only; photo bytes stay on disk."""
from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class ObjectKey:
    photo_id: str
    variant: str

@dataclass(frozen=True, slots=True)
class IndexEntry:
    offset: int          # Start of the whole record (not just the payload).
    record_length: int   # Bytes to read in one positional operation.
    size: int            # Image bytes alone.
    deleted: bool        # True when the latest record is a tombstone.

class MemoryIndex:
    """The owning Volume lock protects all access to this dictionary."""
    def __init__(self):
        self._entries: dict[ObjectKey, IndexEntry] = {}

    def get(self, key: ObjectKey) -> IndexEntry | None:
        return self._entries.get(key)

    def set(self, key: ObjectKey, entry: IndexEntry) -> None:
        self._entries[key] = entry

    def items(self):
        return self._entries.items()

    def __len__(self):
        return len(self._entries)
