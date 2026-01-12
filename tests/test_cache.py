"""Tests for thread decision cache."""

import tempfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from gmail_cleanup.cache import (
    CachedDecision,
    CachedReason,
    CacheStats,
    ThreadCache,
    ThreadDecision,
    compute_hash,
)


class TestComputeHash:
    """Tests for compute_hash function."""

    def test_empty_set(self):
        """Test hash of empty set."""
        result = compute_hash(set())
        assert isinstance(result, str)
        assert len(result) == 16

    def test_deterministic(self):
        """Test that hash is deterministic."""
        items = {"a@example.com", "b@example.com"}
        hash1 = compute_hash(items)
        hash2 = compute_hash(items)
        assert hash1 == hash2

    def test_order_independent(self):
        """Test that hash is order-independent."""
        hash1 = compute_hash({"a", "b", "c"})
        hash2 = compute_hash({"c", "a", "b"})
        assert hash1 == hash2

    def test_different_sets_different_hash(self):
        """Test that different sets produce different hashes."""
        hash1 = compute_hash({"a", "b"})
        hash2 = compute_hash({"a", "c"})
        assert hash1 != hash2


class TestThreadCache:
    """Tests for ThreadCache class."""

    @pytest.fixture
    def cache(self):
        """Create a temporary cache for testing."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test_cache.db"
            yield ThreadCache(db_path)

    def test_init_creates_schema(self, cache):
        """Test that initialization creates the schema."""
        # Should be able to get stats without error
        stats = cache.get_stats()
        assert stats.total_entries == 0

    def test_metadata_operations(self, cache):
        """Test setting and getting metadata."""
        cache.set_metadata("test_key", "test_value")
        result = cache.get_metadata("test_key")
        assert result == "test_value"

    def test_metadata_not_found(self, cache):
        """Test getting non-existent metadata."""
        result = cache.get_metadata("nonexistent")
        assert result is None

    def test_keeper_emails_hash(self, cache):
        """Test keeper emails hash operations."""
        cache.set_keeper_emails_hash("abc123")
        result = cache.get_keeper_emails_hash()
        assert result == "abc123"

    def test_keep_labels_hash(self, cache):
        """Test keep labels hash operations."""
        cache.set_keep_labels_hash("def456")
        result = cache.get_keep_labels_hash()
        assert result == "def456"

    def test_last_run_at(self, cache):
        """Test last run timestamp operations."""
        now = datetime.now()
        cache.set_last_run_at(now)
        result = cache.get_last_run_at()
        assert result is not None
        # Allow for small time differences due to serialization
        assert abs((result - now).total_seconds()) < 1

    def test_save_and_get_decision(self, cache):
        """Test saving and retrieving a decision."""
        decision = ThreadDecision(
            thread_id="thread123",
            decision=CachedDecision.KEEP,
            reason=CachedReason.CONTACT,
            detail="test@example.com",
            thread_date=datetime.now(),
            retention_days=None,
        )
        cache.save_decision(decision)

        result = cache.get_decision("thread123")
        assert result is not None
        assert result.thread_id == "thread123"
        assert result.decision == CachedDecision.KEEP
        assert result.reason == CachedReason.CONTACT
        assert result.detail == "test@example.com"

    def test_get_decision_not_found(self, cache):
        """Test getting non-existent decision."""
        result = cache.get_decision("nonexistent")
        assert result is None

    def test_delete_decision(self, cache):
        """Test deleting a decision."""
        decision = ThreadDecision(
            thread_id="thread123",
            decision=CachedDecision.KEEP,
            reason=CachedReason.LABEL,
            thread_date=datetime.now(),
        )
        cache.save_decision(decision)

        # Verify it exists
        assert cache.get_decision("thread123") is not None

        # Delete it
        result = cache.delete_decision("thread123")
        assert result is True

        # Verify it's gone
        assert cache.get_decision("thread123") is None

    def test_delete_decision_not_found(self, cache):
        """Test deleting non-existent decision."""
        result = cache.delete_decision("nonexistent")
        assert result is False

    def test_is_cached_keep(self, cache):
        """Test checking if thread is cached as keep."""
        decision = ThreadDecision(
            thread_id="thread123",
            decision=CachedDecision.KEEP,
            reason=CachedReason.LABEL,
            thread_date=datetime.now(),
        )
        cache.save_decision(decision)

        assert cache.is_cached_keep("thread123") is True
        assert cache.is_cached_keep("nonexistent") is False

    def test_get_cached_thread_ids(self, cache):
        """Test getting all cached thread IDs."""
        for i in range(3):
            decision = ThreadDecision(
                thread_id=f"thread{i}",
                decision=CachedDecision.KEEP,
                reason=CachedReason.LABEL,
                thread_date=datetime.now(),
            )
            cache.save_decision(decision)

        thread_ids = cache.get_cached_thread_ids()
        assert len(thread_ids) == 3
        assert "thread0" in thread_ids
        assert "thread1" in thread_ids
        assert "thread2" in thread_ids

    def test_get_cached_thread_ids_filtered(self, cache):
        """Test getting cached thread IDs filtered by decision."""
        # Add keep decision
        cache.save_decision(ThreadDecision(
            thread_id="keep1",
            decision=CachedDecision.KEEP,
            reason=CachedReason.LABEL,
            thread_date=datetime.now(),
        ))

        # Add deleted decision
        cache.save_decision(ThreadDecision(
            thread_id="deleted1",
            decision=CachedDecision.DELETED,
            reason=CachedReason.LABEL,
            thread_date=datetime.now(),
        ))

        keep_ids = cache.get_cached_thread_ids(CachedDecision.KEEP)
        assert len(keep_ids) == 1
        assert "keep1" in keep_ids

        deleted_ids = cache.get_cached_thread_ids(CachedDecision.DELETED)
        assert len(deleted_ids) == 1
        assert "deleted1" in deleted_ids

    def test_invalidate_by_reason(self, cache):
        """Test invalidating decisions by reason."""
        # Add decisions with different reasons
        cache.save_decision(ThreadDecision(
            thread_id="contact1",
            decision=CachedDecision.KEEP,
            reason=CachedReason.CONTACT,
            thread_date=datetime.now(),
        ))
        cache.save_decision(ThreadDecision(
            thread_id="label1",
            decision=CachedDecision.KEEP,
            reason=CachedReason.LABEL,
            thread_date=datetime.now(),
        ))

        # Invalidate contact-based decisions
        count = cache.invalidate_by_reason(CachedReason.CONTACT)
        assert count == 1

        # Contact decision should be gone
        assert cache.get_decision("contact1") is None
        # Label decision should still exist
        assert cache.get_decision("label1") is not None

    def test_invalidate_expired_retentions(self, cache):
        """Test invalidating expired retention decisions."""
        # Add expired decision (90 days old with 60-day retention)
        old_date = datetime.now() - timedelta(days=90)
        cache.save_decision(ThreadDecision(
            thread_id="expired1",
            decision=CachedDecision.KEEP,
            reason=CachedReason.LABEL_DAYS,
            thread_date=old_date,
            retention_days=60,
        ))

        # Add valid decision (30 days old with 60-day retention)
        recent_date = datetime.now() - timedelta(days=30)
        cache.save_decision(ThreadDecision(
            thread_id="valid1",
            decision=CachedDecision.KEEP,
            reason=CachedReason.LABEL_DAYS,
            thread_date=recent_date,
            retention_days=60,
        ))

        # Invalidate expired
        count = cache.invalidate_expired_retentions()
        assert count == 1

        # Expired should be gone
        assert cache.get_decision("expired1") is None
        # Valid should still exist
        assert cache.get_decision("valid1") is not None

    def test_invalidate_threads(self, cache):
        """Test invalidating specific threads."""
        for i in range(5):
            cache.save_decision(ThreadDecision(
                thread_id=f"thread{i}",
                decision=CachedDecision.KEEP,
                reason=CachedReason.LABEL,
                thread_date=datetime.now(),
            ))

        # Invalidate specific threads
        count = cache.invalidate_threads({"thread1", "thread3"})
        assert count == 2

        # Check what remains
        assert cache.get_decision("thread0") is not None
        assert cache.get_decision("thread1") is None
        assert cache.get_decision("thread2") is not None
        assert cache.get_decision("thread3") is None
        assert cache.get_decision("thread4") is not None

    def test_get_stats(self, cache):
        """Test getting cache statistics."""
        # Add various decisions
        cache.save_decision(ThreadDecision(
            thread_id="label1",
            decision=CachedDecision.KEEP,
            reason=CachedReason.LABEL,
            thread_date=datetime.now(),
        ))
        cache.save_decision(ThreadDecision(
            thread_id="label_days1",
            decision=CachedDecision.KEEP,
            reason=CachedReason.LABEL_DAYS,
            thread_date=datetime.now(),
            retention_days=60,
        ))
        cache.save_decision(ThreadDecision(
            thread_id="contact1",
            decision=CachedDecision.KEEP,
            reason=CachedReason.CONTACT,
            thread_date=datetime.now(),
        ))
        cache.save_decision(ThreadDecision(
            thread_id="contact2",
            decision=CachedDecision.KEEP,
            reason=CachedReason.CONTACT,
            thread_date=datetime.now(),
        ))

        stats = cache.get_stats()
        assert stats.total_entries == 4
        assert stats.keep_by_label == 1
        assert stats.keep_by_label_days == 1
        assert stats.keep_by_contact == 2
        assert stats.deleted == 0

    def test_clear(self, cache):
        """Test clearing the cache."""
        # Add some data
        cache.save_decision(ThreadDecision(
            thread_id="thread1",
            decision=CachedDecision.KEEP,
            reason=CachedReason.LABEL,
            thread_date=datetime.now(),
        ))
        cache.set_keeper_emails_hash("abc123")

        # Clear cache
        cache.clear()

        # Decisions should be gone
        stats = cache.get_stats()
        assert stats.total_entries == 0

        # Metadata (except version) should be gone
        assert cache.get_keeper_emails_hash() is None

    def test_update_existing_decision(self, cache):
        """Test updating an existing decision."""
        # Save initial decision
        cache.save_decision(ThreadDecision(
            thread_id="thread1",
            decision=CachedDecision.KEEP,
            reason=CachedReason.CONTACT,
            detail="old@example.com",
            thread_date=datetime.now(),
        ))

        # Update with new decision
        cache.save_decision(ThreadDecision(
            thread_id="thread1",
            decision=CachedDecision.KEEP,
            reason=CachedReason.LABEL,
            detail="keep",
            thread_date=datetime.now(),
        ))

        # Check updated
        result = cache.get_decision("thread1")
        assert result.reason == CachedReason.LABEL
        assert result.detail == "keep"

        # Should still only be one entry
        stats = cache.get_stats()
        assert stats.total_entries == 1
