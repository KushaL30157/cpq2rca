"""The automation window around migration batches (Phase 41f, design section 9, D-167).

The first batch opens the window: capture -> RESTORE_CHECK -> switch off. A batch that starts while it is open joins
it. Each batch releases its hold when it ends; the last one restores. Opening and closing are serialised by one lock:
batches run in worker threads of the single service process (D-47), so a thread lock (not an asyncio lock) is what
orders them. A batch that arrives while the window is being opened waits until it is open, so it never writes with
automation still on. While the window is open, a heartbeat renews Lease_Expires_At__c; the watchdog (41g) alerts when
a lease expires.
"""
import json
import logging
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from app.automation.deactivate import PrepFailed, deactivate, other_open_window
from app.automation.journal import Journal, now_iso
from app.automation.restore import Options, RestoreResult, restore, restore_check
from app.automation.snapshot import capture

log = logging.getLogger("migration.automation")


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


@dataclass
class Window:
    snapshot_id: str
    name: str
    holders: list[str] = field(default_factory=list)


class WindowManager:
    def __init__(self, settings, org_factory):
        self.settings, self.org_factory = settings, org_factory
        self.lock = threading.Lock()
        self.window: Window | None = None
        self._stop = threading.Event()
        self._stop_recovery = threading.Event()
        self._beat: threading.Thread | None = None

    # ---------------- paths / options ----------------
    @property
    def _db(self):
        return self.settings.data_dir / "automation.db"

    @property
    def _opts(self) -> Options:
        return Options.from_settings(self.settings)

    def _lease(self, org, w: Window, **extra) -> None:
        expires = datetime.now(timezone.utc) + timedelta(minutes=self.settings.automation_lease_minutes)
        org.update("Automation_Snapshot__c", w.snapshot_id, {
            "Lease_Holders__c": json.dumps(w.holders), "Lease_Expires_At__c": _iso(expires),
            "Last_Heartbeat_At__c": now_iso(), **extra})

    def _note(self, org, w: Window, step: str, batch_id: str) -> None:
        """LEASE_OPEN / LEASE_JOIN / LEASE_RELEASE in the snapshot's journal (a record of who held the window)."""
        j = None
        try:
            j = Journal(self._db, org, window_ref=f"{w.snapshot_id}-lease-{uuid.uuid4()}")
            j.resume(w.snapshot_id)
            j.finish(j.start(step, batch_id=batch_id), True, response={"holders": w.holders})
        except Exception:  # noqa: BLE001 - a missing note never stops a batch
            log.exception("automation window %s: could not journal %s", w.name, step)
        finally:
            if j is not None:
                j.close()

    # ---------------- join / release ----------------
    def join(self, batch_id: str) -> Window:
        """Opens the window (first batch) or joins it. Raises PrepFailed / GateClosed / any capture error: then nothing
        is switched off (a failed switch-off has already been compensated)."""
        with self.lock:
            org = self.org_factory()
            if self.window is None:
                other = other_open_window(org)
                if other:
                    raise PrepFailed(f"{other['Name']} is {other['Status__c']} from an earlier run: its automation may "
                                     f"still be off. Restore it first (python -m app.automation.cli restore --snapshot "
                                     f"{other['Name']}); nothing was switched off for this batch")
                self.window = self._open(org, batch_id)
                self._note(org, self.window, "LEASE_OPEN", batch_id)
                self._start_heartbeat()
            else:
                self.window.holders.append(batch_id)
                self._lease(org, self.window)
                self._note(org, self.window, "LEASE_JOIN", batch_id)
                log.info("batch %s joined automation window %s (%s)", batch_id, self.window.name, self.window.holders)
            return self.window

    def _open(self, org, batch_id: str) -> Window:
        s = self.settings
        cap = capture(org, s.automation_backup_dir, self._db, s.expected_org_id)
        log.info("automation window: %s captured for batch %s", cap.name, batch_id)
        restore_check(org, cap.name, s.automation_backup_dir, self._db, self._opts)
        deactivate(org, cap.name, s.automation_backup_dir, self._db, self._opts, batch_id, [batch_id],
                   s.automation_lease_minutes)
        w = Window(cap.snapshot_id, cap.name, [batch_id])
        self._lease(org, w, Opened_By_Batch__c=batch_id)
        log.info("automation window %s open for batch %s", w.name, batch_id)
        return w

    def release(self, batch_id: str) -> RestoreResult | None:
        """Drops this batch's hold. The last holder restores; returns the restore result (None while others hold)."""
        with self.lock:
            w = self.window
            if w is None or batch_id not in w.holders:
                return None
            org = self.org_factory()
            w.holders.remove(batch_id)
            self._note(org, w, "LEASE_RELEASE", batch_id)
            if w.holders:
                self._lease(org, w)
                log.info("batch %s left automation window %s (%s remain)", batch_id, w.name, w.holders)
                return None
            self._stop_heartbeat()
            self.window = None
            try:
                org.update("Automation_Snapshot__c", w.snapshot_id, {"Lease_Holders__c": "[]", "Lease_Expires_At__c": None})
            except Exception:  # noqa: BLE001 - the restore matters more
                log.exception("automation window %s: could not clear the lease", w.name)
            res = restore(org, w.name, self.settings.automation_backup_dir, self._db, self._opts, force=True)
            log.info("automation window %s closed by batch %s: %s", w.name, batch_id, res.status)
            return res

    def restore_now(self, name: str, force: bool, requested_by: str) -> RestoreResult:
        """The console's "Restore now" (41g). Without force it is refused while batches hold the window. With force on
        this process's own window, the window is closed first: running batches finish with automation on, and a new
        batch opens a new window."""
        from app.automation.recovery import note
        with self.lock:
            org = self.org_factory()
            w = self.window
            if w is not None and w.name == name:
                if w.holders and not force:
                    from app.automation.restore import WindowHeld
                    raise WindowHeld(f"{name} is held by running batches {w.holders}; use force to restore anyway")
                self._stop_heartbeat()
                self.window = None
                force = True
            rec = org.query(f"SELECT Id FROM Automation_Snapshot__c WHERE Name = '{name}'")
            if rec:
                note(self._db, org, rec[0]["Id"], "RECOVER", {"source": "Restore now", "by": requested_by,
                                                              "force": force})
            return restore(org, name, self.settings.automation_backup_dir, self._db, self._opts, force=force)

    def state(self) -> dict:
        w = self.window
        return {"open": w is not None, "snapshot": w.name if w else None, "holders": list(w.holders) if w else []}

    # ---------------- heartbeat ----------------
    def _start_heartbeat(self) -> None:
        self._stop.clear()
        self._beat = threading.Thread(target=self._heartbeat, name="automation-heartbeat", daemon=True)
        self._beat.start()

    def _stop_heartbeat(self) -> None:
        self._stop.set()

    def _heartbeat(self) -> None:
        while not self._stop.wait(self.settings.automation_heartbeat_s):
            with self.lock:
                w = self.window
                if w is None:
                    return
                try:
                    self._lease(self.org_factory(), w)
                except Exception:  # noqa: BLE001 - the next beat tries again; the watchdog sees an expired lease
                    log.exception("automation window %s: heartbeat failed", w.name)


_MANAGER: WindowManager | None = None
_MANAGER_LOCK = threading.Lock()


def manager() -> WindowManager:
    global _MANAGER
    with _MANAGER_LOCK:
        if _MANAGER is None:
            from app.automation.org import OrgApi
            from app.core.config import get_settings
            _MANAGER = WindowManager(get_settings(), OrgApi)
        return _MANAGER
