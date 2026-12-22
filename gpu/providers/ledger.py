"""Atomic SQLite reservations for explicit external GPU rentals."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from contextlib import contextmanager
import json
import secrets
import sqlite3
from pathlib import Path


class LedgerError(RuntimeError):
    pass


OPEN = ("reserved", "submitted", "active", "cleanup-pending")
CHARGED = ("submitted", "active", "cleanup-pending", "closed", "error")


@dataclass(frozen=True)
class BudgetPolicy:
    campaign_cents: int
    provider_cents: dict[str, int]


@dataclass(frozen=True)
class Lease:
    key: str
    provider: str
    label: str
    cents: int
    deadline: str
    state: str
    resource_id: str | None
    fingerprint: str
    error: str | None


class BudgetLedger:
    def __init__(self, path: str | Path, campaign: str, policy: BudgetPolicy):
        if (type(policy.campaign_cents) is not int or policy.campaign_cents <= 0
                or not policy.provider_cents or set(policy.provider_cents) - {"vast", "runpod"}
                or any(type(value) is not int or value <= 0 for value in policy.provider_cents.values())):
            raise LedgerError("Budget caps must be positive integer cents.")
        if Path(path).is_symlink() or not campaign:
            raise LedgerError("Ledger path and campaign must be safe.")
        self.path, self.campaign, self.policy = Path(path).resolve(), campaign, policy
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as db:
            db.execute("CREATE TABLE IF NOT EXISTS campaigns (campaign TEXT PRIMARY KEY, campaign_cents INTEGER NOT NULL, provider_cents TEXT NOT NULL)")
            db.execute("""CREATE TABLE IF NOT EXISTS leases (
                campaign TEXT NOT NULL, key TEXT NOT NULL, provider TEXT NOT NULL,
                label TEXT NOT NULL, cents INTEGER NOT NULL, deadline TEXT NOT NULL,
                state TEXT NOT NULL, resource_id TEXT, error TEXT,
                PRIMARY KEY (campaign, key), UNIQUE (campaign, label))""")
            columns = {row[1] for row in db.execute("PRAGMA table_info(leases)")}
            if "fingerprint" not in columns:
                db.execute("ALTER TABLE leases ADD COLUMN fingerprint TEXT NOT NULL DEFAULT ''")
            db.execute("INSERT OR IGNORE INTO campaigns VALUES (?, ?, ?)", (campaign, policy.campaign_cents, json.dumps(policy.provider_cents, sort_keys=True)))
            persisted = db.execute("SELECT campaign_cents, provider_cents FROM campaigns WHERE campaign = ?", (campaign,)).fetchone()
            if persisted[0] != policy.campaign_cents or json.loads(persisted[1]) != policy.provider_cents:
                raise LedgerError("Campaign policy differs from the persisted ledger policy.")

    @classmethod
    def open_existing(cls, path: str | Path, campaign: str) -> "BudgetLedger":
        database = Path(path)
        db = sqlite3.connect(database)
        try:
            row = db.execute("SELECT campaign_cents, provider_cents FROM campaigns WHERE campaign = ?", (campaign,)).fetchone()
        finally:
            db.close()
        if row is None:
            raise LedgerError("Campaign does not exist in the ledger.")
        return cls(database, campaign, BudgetPolicy(int(row[0]), json.loads(row[1])))

    def reserve(self, key: str, provider: str, cents: int, deadline: datetime, fingerprint: str = "") -> Lease:
        if not key or type(cents) is not int or cents <= 0 or provider not in self.policy.provider_cents or deadline.tzinfo is None:
            raise LedgerError("Invalid reservation.")
        expires = deadline.astimezone(timezone.utc).isoformat()
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            current = self._get(db, key)
            if current:
                if (current.provider, current.cents, current.fingerprint) != (provider, cents, fingerprint):
                    raise LedgerError("Idempotency key conflicts with an existing reservation.")
                return current
            campaign = self._total(db)
            provider_total = self._total(db, provider)
            if campaign + cents > self.policy.campaign_cents or provider_total + cents > self.policy.provider_cents[provider]:
                raise LedgerError("Budget would be exceeded.")
            label = self._label(key)
            db.execute("INSERT INTO leases (campaign, key, provider, label, cents, deadline, state, resource_id, error, fingerprint) VALUES (?, ?, ?, ?, ?, ?, 'reserved', NULL, NULL, ?)", (self.campaign, key, provider, label, cents, expires, fingerprint))
            return self._get(db, key)  # type: ignore[return-value]

    def submitted(self, key: str) -> Lease:
        return self._transition(key, {"reserved"}, "submitted")

    def claim_submission(self, key: str) -> tuple[Lease, bool]:
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            lease = self._require(db, key)
            if lease.state == "submitted":
                return lease, False
            if lease.state != "reserved":
                return lease, False
            if datetime.fromisoformat(lease.deadline) <= datetime.now(timezone.utc):
                raise LedgerError("The reserved lease has expired.")
            db.execute("UPDATE leases SET state = 'submitted' WHERE campaign = ? AND key = ?", (self.campaign, key))
            return self._require(db, key), True

    def get(self, key: str) -> Lease | None:
        with self._connection() as db:
            return self._get(db, key)

    def bind(self, key: str, resource_id: str) -> Lease:
        if not resource_id:
            raise LedgerError("Resource ID is required.")
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            lease = self._require(db, key)
            if lease.resource_id and lease.resource_id != resource_id:
                raise LedgerError("A different resource is already bound.")
            if lease.state not in {"reserved", "submitted", "active"}:
                raise LedgerError("Lease cannot be bound in its current state.")
            db.execute("UPDATE leases SET resource_id = ?, state = 'active' WHERE campaign = ? AND key = ?", (resource_id, self.campaign, key))
            return self._require(db, key)

    def close(self, key: str) -> Lease:
        return self._transition(key, set(OPEN), "closed")

    def error(self, key: str, detail: str) -> Lease:
        return self._transition(key, set(OPEN), "error", detail)

    def cleanup_pending(self, key: str, detail: str) -> Lease:
        return self._transition(key, {"reserved", "submitted", "active", "cleanup-pending"}, "cleanup-pending", detail)

    def leases(self, states: tuple[str, ...]) -> list[Lease]:
        with self._connection() as db:
            rows = db.execute("SELECT * FROM leases WHERE campaign = ? AND state IN ({}) ORDER BY deadline".format(",".join("?" for _ in states)), (self.campaign, *states)).fetchall()
        return [self._row(row) for row in rows]

    def _transition(self, key: str, allowed: set[str], target: str, error: str | None = None) -> Lease:
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            lease = self._require(db, key)
            if lease.state == target:
                return lease
            if lease.state not in allowed:
                raise LedgerError("Invalid state transition.")
            db.execute("UPDATE leases SET state = ?, error = ? WHERE campaign = ? AND key = ?", (target, error, self.campaign, key))
            return self._require(db, key)

    def _total(self, db: sqlite3.Connection, provider: str | None = None) -> int:
        states = (*OPEN, *CHARGED)
        query = "SELECT COALESCE(SUM(cents), 0) FROM leases WHERE campaign = ? AND state IN ({})".format(",".join("?" for _ in states))
        params: tuple[object, ...] = (self.campaign, *states)
        if provider:
            query += " AND provider = ?"
            params += (provider,)
        return int(db.execute(query, params).fetchone()[0])

    def _get(self, db: sqlite3.Connection, key: str) -> Lease | None:
        row = db.execute("SELECT * FROM leases WHERE campaign = ? AND key = ?", (self.campaign, key)).fetchone()
        return self._row(row) if row else None

    def _require(self, db: sqlite3.Connection, key: str) -> Lease:
        lease = self._get(db, key)
        if not lease:
            raise LedgerError("Unknown lease.")
        return lease

    @contextmanager
    def _connection(self):
        db = sqlite3.connect(self.path, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA busy_timeout=5000")
        try:
            yield db
        except Exception:
            db.rollback()
            raise
        else:
            db.commit()
        finally:
            db.close()

    def _label(self, key: str) -> str:
        campaign = "".join(c for c in self.campaign.lower() if c.isalnum() or c == "-")[:20]
        safe_key = "".join(c for c in key.lower() if c.isalnum())[:16]
        return f"cozy-modules-ctl-{campaign}-{safe_key}-{secrets.token_hex(6)}"

    @staticmethod
    def _row(row: sqlite3.Row) -> Lease:
        return Lease(row["key"], row["provider"], row["label"], row["cents"], row["deadline"], row["state"], row["resource_id"], row["fingerprint"], row["error"])
