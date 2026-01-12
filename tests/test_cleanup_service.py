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
