"""Remembers accepted batchIds in a small SQLite file (D-48), so a repeated POST returns 409 with the original requestId."""
import sqlite3
from pathlib import Path


class IdempotencyStore:
    def __init__(self, db_path: Path):
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path
        with self._connect() as c:
            c.execute("CREATE TABLE IF NOT EXISTS requests (batch_id TEXT PRIMARY KEY, request_id TEXT NOT NULL)")

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def claim(self, batch_id: str, request_id: str) -> str | None:
        """Stores batch_id -> request_id. Returns None if it is new, or the ORIGINAL request_id if it was already accepted."""
        with self._connect() as c:
            try:
                c.execute("INSERT INTO requests (batch_id, request_id) VALUES (?, ?)", (batch_id, request_id))
                return None
            except sqlite3.IntegrityError:
                row = c.execute("SELECT request_id FROM requests WHERE batch_id = ?", (batch_id,)).fetchone()
                return row[0]
