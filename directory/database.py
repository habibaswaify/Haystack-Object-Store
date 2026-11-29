import sqlite3
import json

DB_FILE = "directory.db"

def init_db():
    """Creates the metadata table if it does not exist."""
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS photo_metadata (
            id TEXT PRIMARY KEY,
            replicas TEXT NOT NULL,
            sizes TEXT NOT NULL,
            format TEXT NOT NULL,
            deleted INTEGER DEFAULT 0
        )
    """)
    conn.commit()
    conn.close()

def save_metadata(photo_id: str, replicas: list, sizes: list, fmt: str):
    """Saves new photo metadata to SQLite."""
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute(
        "INSERT OR REPLACE INTO photo_metadata (id, replicas, sizes, format, deleted) VALUES (?, ?, ?, ?, 0)",
        (photo_id, json.dumps(replicas), json.dumps(sizes), fmt)
    )
    conn.commit()
    conn.close()

def get_metadata(photo_id: str):
    """Retrieves photo metadata from SQLite."""
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute("SELECT id, replicas, sizes, format, deleted FROM photo_metadata WHERE id = ?", (photo_id,))
    row = cursor.fetchone()
    conn.close()

    if not row:
        return None

    return {
        "id": row[0],
        "replicas": json.loads(row[1]),
        "sizes": json.loads(row[2]),
        "format": row[3],
        "deleted": bool(row[4])
    }

def soft_delete_metadata(photo_id: str):
    """Marks a photo as deleted in SQLite."""
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute("UPDATE photo_metadata SET deleted = 1 WHERE id = ?", (photo_id,))
    conn.commit()
    conn.close()