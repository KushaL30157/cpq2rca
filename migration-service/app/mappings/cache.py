"""Phase 36 (D-153): the working copy of the custom mappings, in memory, so no migration run and no screen load reads
Migration_Field_Mapping__c.

  startup  one query loads every record (active and deactivated); a failure is kept and retried on the next use
  writes   every create / deactivate / delete goes through this service: Salesforce first, then the cache (a failed
           write leaves the cache as it was); each change bumps the version
  reload   POST /v1/mappings/reload re-reads Salesforce (after a data fix or a restore)

Valid while the service runs as one process (D-47). Several replicas would need a staleness check per batch.
"""
import logging
import threading
from collections.abc import Callable

from app.mappings import store
from app.sf.auth import SalesforceClient

log = logging.getLogger("migration.mappings")


class MappingCache:
    def __init__(self):
        self._lock = threading.RLock()
        self._records: dict[str, dict] = {}
        self.loaded = False
        self.version = 0
        self.error: str | None = None

    # ------------------------------------------------------------------ load
    def reload(self, sf: SalesforceClient) -> None:
        with self._lock:
            try:
                rows = store.load_all(sf)
            except Exception as e:  # noqa: BLE001 - kept and shown on the screen; the next use retries
                self.error = f"{type(e).__name__}: {e}"
                log.warning("custom mappings not loaded: %s", self.error)
                raise
            self._records = {r["Id"]: r for r in rows}
            self.loaded, self.error = True, None
            self.version += 1
            log.info("custom mappings loaded: %d record(s), version %d", len(rows), self.version)

    def ensure_loaded(self, sf_factory: Callable[[], SalesforceClient]) -> None:
        with self._lock:
            if not self.loaded:
                self.reload(sf_factory())

    # ------------------------------------------------------------------ write-through (Salesforce already succeeded)
    def put(self, record: dict) -> None:
        with self._lock:
            self._records[record["Id"]] = record
            self.version += 1

    def remove(self, record_id: str) -> None:
        with self._lock:
            self._records.pop(record_id, None)
            self.version += 1

    # ------------------------------------------------------------------ read
    @property
    def lock(self) -> threading.RLock:
        """Held around a whole mutation (validate, write, update), so two requests can't race."""
        return self._lock

    def get(self, record_id: str) -> dict | None:
        with self._lock:
            return self._records.get(record_id)

    def records(self, include_inactive: bool = False) -> list[dict]:
        with self._lock:
            rows = list(self._records.values())
        rows = rows if include_inactive else [r for r in rows if r.get("Active__c")]
        return sorted(rows, key=lambda r: r.get("Name") or "")

    def active_targets(self, target_object: str, exclude_id: str | None = None) -> set[str]:
        return {r["Target_Field__c"] for r in self.records()
                if r.get("Target_Object__c") == target_object and r["Id"] != exclude_id}

    def reset(self) -> None:
        """Tests only."""
        with self._lock:
            self._records, self.loaded, self.version, self.error = {}, False, 0, None


CACHE = MappingCache()
