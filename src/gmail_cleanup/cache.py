"""Thread decision cache using SQLite for efficient re-processing."""

import hashlib
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Set

from pydantic import BaseModel, Field

from gmail_cleanup.logging_config import get_logger

logger = get_logger("cache")

# Cache schema version - increment when schema changes
CACHE_VERSION = 1


class CachedDecision(str, Enum):
    """Decision type for a cached thread."""

    KEEP = "keep"
    DELETED = "deleted"


class CachedReason(str, Enum):
    """Reason for the cached decision."""

    LABEL = "label"  # KEEP label (permanent)
    LABEL_DAYS = "label_days"  # KEEP_nnn label (time-based)
    CONTACT = "contact"  # Keeper contact match


class ThreadDecision(BaseModel):
    """Cached decision for a thread."""

    thread_id: str
    decision: CachedDecision
    reason: CachedReason
    detail: Optional[str] = None  # label name or contact email
    thread_date: datetime
    retention_days: Optional[int] = None  # for KEEP_nnn labels
    checked_at: datetime = Field(default_factory=datetime.now)


class CacheStats(BaseModel):
    """Statistics about cache contents."""

    total_entries: int = 0
    keep_by_label: int = 0
    keep_by_label_days: int = 0
    keep_by_contact: int = 0
    deleted: int = 0


def compute_hash(items: Set[str]) -> str:
    """Compute a deterministic hash of a set of strings.

    Args:
        items: Set of strings to hash

    Returns:
        SHA256 hash of sorted items
    """
    sorted_items = sorted(items)
    content = ",".join(sorted_items)
    return hashlib.sha256(content.encode()).hexdigest()[:16]


class ThreadCache:
    """SQLite-based cache for thread decisions.

    Stores decisions about threads to avoid re-processing on subsequent runs.
    Supports invalidation when keeper contacts or labels change.
    """

    def __init__(self, db_path: Path):
        """Initialize the cache.

        Args:
            db_path: Path to SQLite database file
        """
        self.db_path = db_path
        self._ensure_schema()

    @contextmanager
    def _get_connection(self) -> Iterator[sqlite3.Connection]:
        """Get a database connection with proper cleanup."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _ensure_schema(self) -> None:
        """Create database schema if it doesn't exist."""
        with self._get_connection() as conn:
            cursor = conn.cursor()

            # Cache metadata table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS cache_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # Thread decisions table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS thread_decisions (
                    thread_id TEXT PRIMARY KEY,
                    decision TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    detail TEXT,
                    thread_date TIMESTAMP NOT NULL,
                    retention_days INTEGER,
                    checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # Create indexes
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_decision
                ON thread_decisions(decision)
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_reason
                ON thread_decisions(reason)
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_checked_at
                ON thread_decisions(checked_at)
            """)

            # Check/set schema version
            cursor.execute(
                "SELECT value FROM cache_meta WHERE key = 'version'"
            )
            row = cursor.fetchone()
            if row is None:
                cursor.execute(
                    "INSERT INTO cache_meta (key, value) VALUES ('version', ?)",
                    (str(CACHE_VERSION),),
                )
            elif int(row["value"]) != CACHE_VERSION:
                logger.warning(
                    "Cache version mismatch, clearing cache",
                    stored_version=row["value"],
                    current_version=CACHE_VERSION,
                )
                self._clear_all_decisions(cursor)
                cursor.execute(
                    "UPDATE cache_meta SET value = ?, updated_at = CURRENT_TIMESTAMP "
                    "WHERE key = 'version'",
                    (str(CACHE_VERSION),),
                )

    def _clear_all_decisions(self, cursor: sqlite3.Cursor) -> None:
        """Clear all cached decisions."""
        cursor.execute("DELETE FROM thread_decisions")

    # =========================================================================
    # Metadata Operations
    # =========================================================================

    def get_metadata(self, key: str) -> Optional[str]:
        """Get a metadata value.

        Args:
            key: Metadata key

        Returns:
            Value if exists, None otherwise
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT value FROM cache_meta WHERE key = ?", (key,))
            row = cursor.fetchone()
            return row["value"] if row else None

    def set_metadata(self, key: str, value: str) -> None:
        """Set a metadata value.

        Args:
            key: Metadata key
            value: Metadata value
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO cache_meta (key, value, updated_at)
                VALUES (?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (key, value),
            )

    def get_keeper_emails_hash(self) -> Optional[str]:
        """Get stored hash of keeper emails."""
        return self.get_metadata("keeper_emails_hash")

    def set_keeper_emails_hash(self, hash_value: str) -> None:
        """Store hash of keeper emails."""
        self.set_metadata("keeper_emails_hash", hash_value)

    def get_keep_labels_hash(self) -> Optional[str]:
        """Get stored hash of KEEP_* labels."""
        return self.get_metadata("keep_labels_hash")

    def set_keep_labels_hash(self, hash_value: str) -> None:
        """Store hash of KEEP_* labels."""
        self.set_metadata("keep_labels_hash", hash_value)

    def get_last_run_at(self) -> Optional[datetime]:
        """Get timestamp of last run."""
        value = self.get_metadata("last_run_at")
        if value:
            return datetime.fromisoformat(value)
        return None

    def set_last_run_at(self, timestamp: datetime) -> None:
        """Store timestamp of last run."""
        self.set_metadata("last_run_at", timestamp.isoformat())

    # =========================================================================
    # Decision Operations
    # =========================================================================

    def get_decision(self, thread_id: str) -> Optional[ThreadDecision]:
        """Get cached decision for a thread.

        Args:
            thread_id: Gmail thread ID

        Returns:
            ThreadDecision if cached, None otherwise
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT * FROM thread_decisions WHERE thread_id = ?",
                (thread_id,),
            )
            row = cursor.fetchone()
            if row:
                return ThreadDecision(
                    thread_id=row["thread_id"],
                    decision=CachedDecision(row["decision"]),
                    reason=CachedReason(row["reason"]),
                    detail=row["detail"],
                    thread_date=datetime.fromisoformat(row["thread_date"]),
                    retention_days=row["retention_days"],
                    checked_at=datetime.fromisoformat(row["checked_at"]),
                )
            return None

    def save_decision(self, decision: ThreadDecision) -> None:
        """Save a thread decision to cache.

        Args:
            decision: Decision to save
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO thread_decisions
                    (thread_id, decision, reason, detail, thread_date,
                     retention_days, checked_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(thread_id) DO UPDATE SET
                    decision = excluded.decision,
                    reason = excluded.reason,
                    detail = excluded.detail,
                    thread_date = excluded.thread_date,
                    retention_days = excluded.retention_days,
                    checked_at = excluded.checked_at
                """,
                (
                    decision.thread_id,
                    decision.decision.value,
                    decision.reason.value,
                    decision.detail,
                    decision.thread_date.isoformat(),
                    decision.retention_days,
                    decision.checked_at.isoformat(),
                ),
            )

    def delete_decision(self, thread_id: str) -> bool:
        """Delete a cached decision.

        Args:
            thread_id: Gmail thread ID

        Returns:
            True if deleted, False if not found
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "DELETE FROM thread_decisions WHERE thread_id = ?",
                (thread_id,),
            )
            return cursor.rowcount > 0

    def get_cached_thread_ids(self, decision: Optional[CachedDecision] = None) -> Set[str]:
        """Get all cached thread IDs.

        Args:
            decision: Optional filter by decision type

        Returns:
            Set of thread IDs
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()
            if decision:
                cursor.execute(
                    "SELECT thread_id FROM thread_decisions WHERE decision = ?",
                    (decision.value,),
                )
            else:
                cursor.execute("SELECT thread_id FROM thread_decisions")
            return {row["thread_id"] for row in cursor.fetchall()}

    def is_cached_keep(self, thread_id: str) -> bool:
        """Check if thread is cached as 'keep'.

        Args:
            thread_id: Gmail thread ID

        Returns:
            True if cached as keep, False otherwise
        """
        decision = self.get_decision(thread_id)
        return decision is not None and decision.decision == CachedDecision.KEEP

    # =========================================================================
    # Invalidation Operations
    # =========================================================================

    def invalidate_by_reason(self, reason: CachedReason) -> int:
        """Invalidate all decisions with a specific reason.

        Args:
            reason: Reason to invalidate

        Returns:
            Number of decisions invalidated
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "DELETE FROM thread_decisions WHERE reason = ?",
                (reason.value,),
            )
            count = cursor.rowcount
            logger.info(
                "Invalidated cached decisions",
                reason=reason.value,
                count=count,
            )
            return count

    def invalidate_expired_retentions(self) -> int:
        """Invalidate KEEP_nnn decisions where retention has expired.

        Returns:
            Number of decisions invalidated
        """
        now = datetime.now()
        with self._get_connection() as conn:
            cursor = conn.cursor()

            # Find expired entries
            cursor.execute(
                """
                SELECT thread_id, thread_date, retention_days
                FROM thread_decisions
                WHERE reason = ? AND retention_days IS NOT NULL
                """,
                (CachedReason.LABEL_DAYS.value,),
            )

            expired_ids = []
            for row in cursor.fetchall():
                thread_date = datetime.fromisoformat(row["thread_date"])
                retention_days = row["retention_days"]
                age_days = (now - thread_date).days
                if age_days > retention_days:
                    expired_ids.append(row["thread_id"])

            # Delete expired entries
            if expired_ids:
                placeholders = ",".join("?" * len(expired_ids))
                cursor.execute(
                    f"DELETE FROM thread_decisions WHERE thread_id IN ({placeholders})",
                    expired_ids,
                )

            if expired_ids:
                logger.info(
                    "Invalidated expired retention decisions",
                    count=len(expired_ids),
                )
            return len(expired_ids)

    def invalidate_threads(self, thread_ids: Set[str]) -> int:
        """Invalidate specific threads.

        Args:
            thread_ids: Set of thread IDs to invalidate

        Returns:
            Number of decisions invalidated
        """
        if not thread_ids:
            return 0

        with self._get_connection() as conn:
            cursor = conn.cursor()
            placeholders = ",".join("?" * len(thread_ids))
            cursor.execute(
                f"DELETE FROM thread_decisions WHERE thread_id IN ({placeholders})",
                list(thread_ids),
            )
            return cursor.rowcount

    # =========================================================================
    # Statistics and Maintenance
    # =========================================================================

    def get_stats(self) -> CacheStats:
        """Get cache statistics.

        Returns:
            CacheStats with counts by decision/reason
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()

            stats = CacheStats()

            cursor.execute("SELECT COUNT(*) as cnt FROM thread_decisions")
            stats.total_entries = cursor.fetchone()["cnt"]

            cursor.execute(
                "SELECT COUNT(*) as cnt FROM thread_decisions "
                "WHERE decision = ? AND reason = ?",
                (CachedDecision.KEEP.value, CachedReason.LABEL.value),
            )
            stats.keep_by_label = cursor.fetchone()["cnt"]

            cursor.execute(
                "SELECT COUNT(*) as cnt FROM thread_decisions "
                "WHERE decision = ? AND reason = ?",
                (CachedDecision.KEEP.value, CachedReason.LABEL_DAYS.value),
            )
            stats.keep_by_label_days = cursor.fetchone()["cnt"]

            cursor.execute(
                "SELECT COUNT(*) as cnt FROM thread_decisions "
                "WHERE decision = ? AND reason = ?",
                (CachedDecision.KEEP.value, CachedReason.CONTACT.value),
            )
            stats.keep_by_contact = cursor.fetchone()["cnt"]

            cursor.execute(
                "SELECT COUNT(*) as cnt FROM thread_decisions WHERE decision = ?",
                (CachedDecision.DELETED.value,),
            )
            stats.deleted = cursor.fetchone()["cnt"]

            return stats

    def prune_old_entries(self, days: int = 90) -> int:
        """Remove entries older than specified days.

        Args:
            days: Remove entries older than this many days

        Returns:
            Number of entries removed
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                DELETE FROM thread_decisions
                WHERE checked_at < datetime('now', ?)
                """,
                (f"-{days} days",),
            )
            count = cursor.rowcount
            if count:
                logger.info("Pruned old cache entries", count=count, days=days)
            return count

    def clear(self) -> None:
        """Clear all cached decisions and metadata."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM thread_decisions")
            cursor.execute(
                "DELETE FROM cache_meta WHERE key != 'version'"
            )
            logger.info("Cache cleared")
