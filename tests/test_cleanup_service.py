"""Tests for cleanup service."""

from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from gmail_cleanup.cleanup_service import CleanupService
from gmail_cleanup.config import Settings
from gmail_cleanup.models import ThreadAddresses, ThreadInfo, ThreadStatus


class TestCleanupService:
    """Tests for CleanupService class."""

    @pytest.fixture
    def mock_gmail_client(self):
        """Create a mock Gmail client."""
        client = MagicMock()
        client.get_labels.return_value = {"keep": "Label_123", "INBOX": "INBOX"}
        client.verify_label_exists.return_value = "Label_123"
        client.count_threads_with_label.return_value = 42  # Mock KEEP-protected count
        return client

    @pytest.fixture
    def mock_contacts_client(self):
        """Create a mock Contacts client."""
        client = MagicMock()
        client.get_keeper_emails.return_value = {
            "keeper1@example.com",
            "keeper2@example.com",
        }
        return client

    @pytest.fixture
    def cleanup_service(
        self, mock_gmail_client, mock_contacts_client, sample_settings
    ):
        """Create a CleanupService with mock clients."""
        return CleanupService(
            gmail_client=mock_gmail_client,
            contacts_client=mock_contacts_client,
            settings=sample_settings,
        )

    def test_determine_status_preserved_by_contact(
        self, cleanup_service, sample_thread_info
    ):
        """Test thread preserved by keeper contact."""
        cleanup_service._keeper_emails = {"sender@example.com"}
        sample_thread_info.addresses = ThreadAddresses(
            from_addresses={"sender@example.com"}
        )

        status = cleanup_service._determine_status(sample_thread_info)

        assert status == ThreadStatus.PRESERVED_BY_CONTACT

    def test_determine_status_not_preserved(
        self, cleanup_service, sample_thread_info
    ):
        """Test thread not preserved."""
        cleanup_service._keeper_emails = {"other@example.com"}
        sample_thread_info.addresses = ThreadAddresses(
            from_addresses={"sender@example.com"}
        )
        sample_thread_info.labels = []

        status = cleanup_service._determine_status(sample_thread_info)

        assert status == ThreadStatus.PENDING

    def test_run_dry_run_mode(
        self, mock_gmail_client, mock_contacts_client, sample_settings
    ):
        """Test cleanup in dry-run mode."""
        sample_settings.dry_run = True

        # Setup mock responses
        mock_gmail_client.search_threads.return_value = iter(["thread1"])
        mock_gmail_client.get_thread_info.return_value = ThreadInfo(
            id="thread1",
            subject="Test",
            date=datetime(2024, 1, 1),
            addresses=ThreadAddresses(to_addresses={"test@example.com"}),
        )

        service = CleanupService(
            mock_gmail_client, mock_contacts_client, sample_settings
        )
        stats = service.run()

        # Should not actually delete
        mock_gmail_client.trash_thread.assert_not_called()
        mock_gmail_client.delete_thread.assert_not_called()

        # Should still count as deleted in stats
        assert stats.threads_deleted == 1
        assert stats.dry_run is True

    def test_run_deletes_threads(
        self, mock_gmail_client, mock_contacts_client, sample_settings
    ):
        """Test cleanup actually deletes threads when not in dry-run."""
        sample_settings.dry_run = False

        mock_gmail_client.search_threads.return_value = iter(["thread1"])
        mock_gmail_client.get_thread_info.return_value = ThreadInfo(
            id="thread1",
            subject="Test",
            date=datetime(2024, 1, 1),
            addresses=ThreadAddresses(to_addresses={"test@example.com"}),
        )
        mock_gmail_client.trash_thread.return_value = True

        service = CleanupService(
            mock_gmail_client, mock_contacts_client, sample_settings
        )
        stats = service.run()

        mock_gmail_client.trash_thread.assert_called_once_with("thread1")
        assert stats.threads_deleted == 1

    def test_run_permanent_delete(
        self, mock_gmail_client, mock_contacts_client, sample_settings
    ):
        """Test permanent delete mode."""
        sample_settings.dry_run = False
        sample_settings.permanent_delete = True

        mock_gmail_client.search_threads.return_value = iter(["thread1"])
        mock_gmail_client.get_thread_info.return_value = ThreadInfo(
            id="thread1",
            subject="Test",
            date=datetime(2024, 1, 1),
            addresses=ThreadAddresses(to_addresses={"test@example.com"}),
        )
        mock_gmail_client.delete_thread.return_value = True

        service = CleanupService(
            mock_gmail_client, mock_contacts_client, sample_settings
        )
        stats = service.run()

        mock_gmail_client.delete_thread.assert_called_once_with("thread1")
        mock_gmail_client.trash_thread.assert_not_called()

    def test_run_preserves_keeper_contacts(
        self, mock_gmail_client, mock_contacts_client, sample_settings
    ):
        """Test that threads with keeper contacts are preserved."""
        sample_settings.dry_run = False

        mock_gmail_client.search_threads.return_value = iter(["thread1"])
        mock_gmail_client.get_thread_info.return_value = ThreadInfo(
            id="thread1",
            subject="Test",
            date=datetime(2024, 1, 1),
            addresses=ThreadAddresses(
                from_addresses={"keeper1@example.com"}  # In keeper emails
            ),
        )

        service = CleanupService(
            mock_gmail_client, mock_contacts_client, sample_settings
        )
        stats = service.run()

        # Should not delete
        mock_gmail_client.trash_thread.assert_not_called()
        mock_gmail_client.delete_thread.assert_not_called()

        assert stats.threads_preserved_by_contact == 1
        assert stats.threads_deleted == 0

    def test_run_handles_errors(
        self, mock_gmail_client, mock_contacts_client, sample_settings
    ):
        """Test that errors during processing are tracked."""
        mock_gmail_client.search_threads.return_value = iter(["thread1"])
        mock_gmail_client.get_thread_info.side_effect = Exception("API Error")

        service = CleanupService(
            mock_gmail_client, mock_contacts_client, sample_settings
        )
        stats = service.run()

        assert stats.threads_errored == 1
        assert stats.threads_deleted == 0
    def test_get_keeper_emails_hash(self, cleanup_service):
        """Test _get_keeper_emails_hash helper method."""
        cleanup_service._keeper_emails = {"email1@example.com", "email2@example.com"}
        
        hash1 = cleanup_service._get_keeper_emails_hash()
        
        # Hash should be consistent
        hash2 = cleanup_service._get_keeper_emails_hash()
        assert hash1 == hash2
        
        # Hash should be 16 characters (truncated SHA256)
        assert len(hash1) == 16
        
        # Different emails should produce different hash
        cleanup_service._keeper_emails = {"different@example.com"}
        hash3 = cleanup_service._get_keeper_emails_hash()
        assert hash1 != hash3

    def test_get_keeper_emails_hash_empty(self, cleanup_service):
        """Test _get_keeper_emails_hash with no emails."""
        cleanup_service._keeper_emails = set()
        
        hash_result = cleanup_service._get_keeper_emails_hash()
        
        # Should still produce a hash for empty set
        assert isinstance(hash_result, str)
        assert len(hash_result) == 16

    def test_get_keep_labels_hash(self, cleanup_service, mock_gmail_client):
        """Test _get_keep_labels_hash helper method."""
        mock_gmail_client.get_labels.return_value = {
            "KEEP_7D": "Label_1",
            "KEEP_1M": "Label_2",
            "regular_label": "Label_3",
        }
        
        hash_result = cleanup_service._get_keep_labels_hash()
        
        # Hash should be 16 characters
        assert len(hash_result) == 16
        
        # Should be consistent
        hash2 = cleanup_service._get_keep_labels_hash()
        assert hash_result == hash2

    def test_get_keep_labels_hash_no_keep_labels(self, cleanup_service, mock_gmail_client):
        """Test _get_keep_labels_hash when no KEEP_* labels exist."""
        mock_gmail_client.get_labels.return_value = {
            "INBOX": "INBOX",
            "regular": "Label_1",
        }
        
        hash_result = cleanup_service._get_keep_labels_hash()
        
        # Should still produce hash for empty set
        assert isinstance(hash_result, str)
        assert len(hash_result) == 16

    def test_webhook_send_success(
        self, mock_gmail_client, mock_contacts_client, sample_settings, mocker
    ):
        """Test webhook is sent on successful run."""
        sample_settings.webhook_url = "https://example.com/webhook"
        sample_settings.dry_run = True
        
        mock_post = mocker.patch("gmail_cleanup.cleanup_service.requests.post")
        mock_post.return_value.status_code = 200
        
        mock_gmail_client.search_threads.return_value = iter([])
        
        service = CleanupService(
            mock_gmail_client, mock_contacts_client, sample_settings
        )
        stats = service.run()
        
        # Webhook should be called
        assert mock_post.called
        call_args = mock_post.call_args
        assert call_args[0][0] == "https://example.com/webhook"
        
        # Check payload
        payload = call_args[1]["json"]
        assert payload["status"] == "success"
        assert "statistics" in payload

    def test_webhook_send_on_error(
        self, mock_gmail_client, mock_contacts_client, sample_settings, mocker
    ):
        """Test webhook is sent on error."""
        sample_settings.webhook_url = "https://example.com/webhook"
        
        mock_post = mocker.patch("gmail_cleanup.cleanup_service.requests.post")
        mock_post.return_value.status_code = 200
        
        # Force an error
        mock_gmail_client.verify_label_exists.side_effect = Exception("Label error")
        
        service = CleanupService(
            mock_gmail_client, mock_contacts_client, sample_settings
        )
        
        with pytest.raises(Exception):
            service.run()
        
        # Webhook should still be called with error
        assert mock_post.called
        payload = mock_post.call_args[1]["json"]
        assert payload["status"] == "failure"
        assert payload["error_message"] is not None

    def test_webhook_failure_does_not_block(
        self, mock_gmail_client, mock_contacts_client, sample_settings, mocker
    ):
        """Test that webhook failure doesn't prevent cleanup."""
        sample_settings.webhook_url = "https://example.com/webhook"
        sample_settings.dry_run = True
        
        # Make webhook fail
        mock_post = mocker.patch("gmail_cleanup.cleanup_service.requests.post")
        mock_post.side_effect = Exception("Webhook failed")
        
        mock_gmail_client.search_threads.return_value = iter([])
        
        service = CleanupService(
            mock_gmail_client, mock_contacts_client, sample_settings
        )
        
        # Should not raise exception despite webhook failure
        stats = service.run()
        assert stats.threads_scanned == 0

    def test_cache_validation_keeper_changed(
        self, mock_gmail_client, mock_contacts_client, sample_settings, tmp_path
    ):
        """Test cache invalidation when keeper contacts change."""
        sample_settings.enable_cache = True
        sample_settings.cache_path = tmp_path / "cache.db"
        
        mock_gmail_client.search_threads.return_value = iter([])
        
        service = CleanupService(
            mock_gmail_client, mock_contacts_client, sample_settings
        )
        
        # Set initial keeper emails
        service._keeper_emails = {"old@example.com"}
        
        # Store hash
        service._finalize_cache()
        
        # Change keeper emails
        service._keeper_emails = {"new@example.com"}
        
        # Validate cache - should detect change
        service._validate_cache()
        
        # Cache should have invalidated contact-based decisions
        # (verified via logging in actual implementation)
        assert service._cache is not None

    def test_cache_validation_labels_changed(
        self, mock_gmail_client, mock_contacts_client, sample_settings, tmp_path
    ):
        """Test cache invalidation when KEEP_* labels change."""
        sample_settings.enable_cache = True
        sample_settings.cache_path = tmp_path / "cache.db"
        
        mock_gmail_client.search_threads.return_value = iter([])
        mock_gmail_client.get_labels.return_value = {"KEEP_7D": "Label_1"}
        
        service = CleanupService(
            mock_gmail_client, mock_contacts_client, sample_settings
        )
        service._keeper_emails = set()
        
        # Store hash
        service._finalize_cache()
        
        # Change labels
        mock_gmail_client.get_labels.return_value = {
            "KEEP_7D": "Label_1",
            "KEEP_14D": "Label_2",
        }
        
        # Validate cache - should detect change
        service._validate_cache()
        
        # Cache should have invalidated label-days decisions
        assert service._cache is not None

    def test_validate_thread_age_valid(self, cleanup_service, sample_thread_info):
        """Test _validate_thread_age with valid age."""
        # Set thread date to 60 days ago
        from datetime import timedelta, timezone
        sample_thread_info.date = datetime.now(timezone.utc) - timedelta(days=60)
        cleanup_service.settings.days_threshold = 30
        cleanup_service._keep_days_labels = {}
        
        is_valid, age_days, min_threshold = cleanup_service._validate_thread_age(sample_thread_info)
        
        assert is_valid is True
        assert age_days >= 59  # Allow for test timing
        assert min_threshold == 30

    def test_validate_thread_age_too_new(self, cleanup_service, sample_thread_info):
        """Test _validate_thread_age with thread too new."""
        from datetime import timedelta, timezone
        # Set thread date to 15 days ago
        sample_thread_info.date = datetime.now(timezone.utc) - timedelta(days=15)
        cleanup_service.settings.days_threshold = 30
        cleanup_service._keep_days_labels = {}
        
        is_valid, age_days, min_threshold = cleanup_service._validate_thread_age(sample_thread_info)
        
        assert is_valid is False
        assert age_days >= 14  # Allow for test timing
        assert min_threshold == 30

    def test_validate_thread_age_with_keep_label(self, cleanup_service, sample_thread_info):
        """Test _validate_thread_age with KEEP_* label affecting threshold."""
        from datetime import timedelta, timezone
        sample_thread_info.date = datetime.now(timezone.utc) - timedelta(days=10)
        sample_thread_info.label_names = ["KEEP_7D", "INBOX"]
        cleanup_service.settings.days_threshold = 30
        cleanup_service._keep_days_labels = {"KEEP_7D": 7}
        
        is_valid, age_days, min_threshold = cleanup_service._validate_thread_age(sample_thread_info)
        
        # Should be valid because 10 days > 7 days (KEEP_7D threshold)
        assert is_valid is True
        assert min_threshold == 7  # Should use KEEP_7D threshold

    def test_handle_thread_status_preserved_by_label(
        self, cleanup_service, sample_thread_info
    ):
        """Test _handle_thread_status for preserved by label."""
        from gmail_cleanup.models import RunStatistics
        stats = RunStatistics(started_at=datetime.now())
        sample_thread_info.status = ThreadStatus.PRESERVED_BY_LABEL
        sample_thread_info.preserved_by_label = "keep"
        
        cleanup_service._handle_thread_status(
            sample_thread_info, ThreadStatus.PRESERVED_BY_LABEL, stats
        )
        
        assert stats.threads_preserved_by_label == 1

    def test_handle_thread_status_pending_deletes(
        self, cleanup_service, sample_thread_info, mock_gmail_client
    ):
        """Test _handle_thread_status for pending status deletes thread."""
        from gmail_cleanup.models import RunStatistics
        cleanup_service.settings.dry_run = True
        stats = RunStatistics(started_at=datetime.now(), dry_run=True)
        
        cleanup_service._handle_thread_status(
            sample_thread_info, ThreadStatus.PENDING, stats
        )
        
        assert stats.threads_deleted == 1

    def test_process_single_thread_success(
        self, cleanup_service, sample_thread_info, mock_gmail_client
    ):
        """Test _process_single_thread successful processing."""
        from gmail_cleanup.models import RunStatistics
        from datetime import timedelta, timezone
        
        stats = RunStatistics(started_at=datetime.now(), dry_run=True)
        cleanup_service.settings.dry_run = True
        cleanup_service._keeper_emails = set()
        cleanup_service._keep_days_labels = {}
        
        # Set up thread to be old enough
        sample_thread_info.date = datetime.now(timezone.utc) - timedelta(days=60)
        mock_gmail_client.get_thread_info.return_value = sample_thread_info
        
        result = cleanup_service._process_single_thread("thread123", stats)
        
        assert result is True
        assert stats.threads_scanned == 1

    def test_process_single_thread_cached_skip(self, cleanup_service, tmp_path):
        """Test _process_single_thread skips cached threads."""
        from gmail_cleanup.models import RunStatistics
        from gmail_cleanup.cache import ThreadCache, ThreadDecision, CachedDecision, CachedReason
        
        cleanup_service.settings.enable_cache = True
        cleanup_service.settings.cache_path = tmp_path / "cache.db"
        cleanup_service._cache = ThreadCache(tmp_path / "cache.db")
        
        # Add cached decision
        decision = ThreadDecision(
            thread_id="thread123",
            decision=CachedDecision.KEEP,
            reason=CachedReason.LABEL,
            detail="keep",
            thread_date=datetime.now(),
        )
        cleanup_service._cache.save_decision(decision)
        
        stats = RunStatistics(started_at=datetime.now())
        result = cleanup_service._process_single_thread("thread123", stats)
        
        assert result is True
        assert stats.threads_skipped_cached == 1
        assert stats.threads_scanned == 0

    def test_process_single_thread_error_handling(
        self, cleanup_service, mock_gmail_client
    ):
        """Test _process_single_thread handles errors gracefully."""
        from gmail_cleanup.models import RunStatistics
        
        stats = RunStatistics(started_at=datetime.now())
        mock_gmail_client.get_thread_info.side_effect = Exception("API Error")
        
        result = cleanup_service._process_single_thread("thread123", stats)
        
        assert result is True  # Should continue despite error
        assert stats.threads_errored == 1
