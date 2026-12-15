"""Write-ahead journal (Phase 41 section 8): every step is written to local SQLite BEFORE the org call it describes, then
finished, then mirrored to Automation_Execution_Journal__c. A crash between the org call and the Salesforce write still
leaves the local row, so recovery (41g) knows what may have happened.

The Salesforce mirror uses Idempotency_Key__c (unique): re-sending a row that is already there is treated as synced.
"""
import json
import logging
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS journal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    window_ref TEXT NOT NULL,          -- local id of the window; the snapshot Id once known
    snapshot_id TEXT,
    seq INTEGER NOT NULL,
    step TEXT NOT NULL,
    status TEXT NOT NULL,              -- Started, Succeeded, Failed
    attempt INTEGER NOT NULL DEFAULT 1,
    component_key TEXT,
    component_id TEXT,
    batch_id TEXT,
    deploy_id TEXT,
    request TEXT,
    response TEXT,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    synced INTEGER NOT NULL DEFAULT 0,
    UNIQUE (window_ref, seq)
);
"""
FIELD_MAX = 131072
log = logging.getLogger("migration.automation")


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def iso_in(minutes: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def parse_iso(value: str | None) -> datetime | None:
    """Salesforce gives 2026-12-14T17:57:24.000+0000; this module writes ...000Z."""
    if not value:
        return None
    return datetime.strptime(value.replace("Z", "+0000"), "%Y-%m-%dT%H:%M:%S.%f%z")


def _text(value) -> str | None:
    if value is None:
        return None
    s = value if isinstance(value, str) else json.dumps(value, default=str)
    return s if len(s) <= FIELD_MAX else s[:FIELD_MAX - 20] + "...[cut]"


@dataclass
class Entry:
    row_id: int
    seq: int
    step: str
    attempt: int


class Journal:
    def __init__(self, db_path: Path, org, window_ref: str):
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(db_path)
        self.db.executescript(SCHEMA)
        self.org, self.window_ref = org, window_ref
        self.snapshot_id: str | None = None
        self.base_seq = 0

    def resume(self, snapshot_id: str) -> None:
        """A later run on an existing snapshot (verify, restore): its steps continue the snapshot's sequence, so
        Sequence__c and Idempotency_Key__c never repeat across runs."""
        local = self.db.execute("SELECT COALESCE(MAX(seq), 0) FROM journal WHERE snapshot_id = ?",
                                (snapshot_id,)).fetchone()[0]
        rows = self.org.query("SELECT MAX(Sequence__c) m FROM Automation_Execution_Journal__c "
                              f"WHERE Snapshot__c = '{snapshot_id}'")
        remote = int((rows[0].get("m") if rows else None) or 0)
        self.base_seq = max(local, remote)
        self.attach(snapshot_id)

    def close(self) -> None:
        self.db.close()

    def attach(self, snapshot_id: str) -> None:
        """The snapshot record now exists: link the local rows to it and mirror them."""
        self.snapshot_id = snapshot_id
        with self.db:
            self.db.execute("UPDATE journal SET snapshot_id = ? WHERE window_ref = ?", (snapshot_id, self.window_ref))
        self.sync()

    def start(self, step: str, request=None, component_key: str | None = None, component_id: str | None = None,
              batch_id: str | None = None, attempt: int = 1) -> Entry:
        with self.db:
            seq = max(self.db.execute("SELECT COALESCE(MAX(seq), 0) FROM journal WHERE window_ref = ?",
                                      (self.window_ref,)).fetchone()[0], self.base_seq) + 1
            cur = self.db.execute(
                "INSERT INTO journal (window_ref, snapshot_id, seq, step, status, attempt, component_key, component_id, "
                "batch_id, request, started_at) VALUES (?, ?, ?, ?, 'Started', ?, ?, ?, ?, ?, ?)",
                (self.window_ref, self.snapshot_id, seq, step, attempt, component_key, component_id, batch_id,
                 _text(request), now_iso()))
        return Entry(cur.lastrowid, seq, step, attempt)

    def finish(self, entry: Entry, ok: bool, response=None, deploy_id: str | None = None) -> None:
        with self.db:
            self.db.execute("UPDATE journal SET status = ?, response = ?, deploy_id = ?, ended_at = ?, synced = 0 "
                            "WHERE id = ?", ("Succeeded" if ok else "Failed", _text(response), deploy_id, now_iso(),
                                             entry.row_id))
        self.sync()

    def is_open(self, entry: Entry) -> bool:
        row = self.db.execute("SELECT status FROM journal WHERE id = ?", (entry.row_id,)).fetchone()
        return bool(row) and row[0] == "Started"

    def rows(self) -> list[dict]:
        cur = self.db.execute("SELECT * FROM journal WHERE window_ref = ? ORDER BY seq", (self.window_ref,))
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    def key(self, row: dict) -> str:
        return f"{row['snapshot_id']}|{row['seq']}|{row['step']}|{row['component_key'] or '-'}|{row['attempt']}"[:255]

    def sync(self) -> int:
        """Mirrors finished, unsynced rows to Salesforce. Never raises: the local row stays and is retried later."""
        if not self.snapshot_id:
            return 0
        sent = 0
        for row in self.rows():
            if row["synced"] or row["status"] == "Started":
                continue
            values = {
                "Snapshot__c": row["snapshot_id"], "Sequence__c": row["seq"], "Step__c": row["step"],
                "Status__c": row["status"], "Attempt__c": row["attempt"], "Component__c": row["component_id"],
                "Batch__c": row["batch_id"], "Deploy_Id__c": row["deploy_id"], "Request__c": row["request"],
                "Response__c": row["response"], "Started_At__c": row["started_at"], "Ended_At__c": row["ended_at"],
                "Idempotency_Key__c": self.key(row)}
            try:
                ok, info = self.org.create_one("Automation_Execution_Journal__c",
                                               {k: v for k, v in values.items() if v is not None})
            except Exception:  # noqa: BLE001 - the org is unreachable; keep the local row for later
                return sent
            if ok or "DUPLICATE_VALUE" in info:
                with self.db:
                    self.db.execute("UPDATE journal SET synced = 1 WHERE id = ?", (row["id"],))
                sent += 1
            else:   # rejected (not a duplicate): the local row stays the record; say so instead of skipping silently
                log.warning("journal %s seq %s %s not mirrored to Salesforce: %s", row["snapshot_id"], row["seq"],
                            row["step"], info)
        return sent
