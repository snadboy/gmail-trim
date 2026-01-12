"""Tests for Gmail client."""

from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from gmail_cleanup.exceptions import LabelNotFoundError
from gmail_cleanup.gmail_client import GmailClient


class TestGmailClient:
    """Tests for GmailClient class."""

    @pytest.fixture
    def gmail_client(self, mock_credentials):
        """Create a GmailClient with mock credentials."""
        with patch("gmail_cleanup.gmail_client.build") as mock_build:
            mock_service = MagicMock()
            mock_build.return_value = mock_service
            client = GmailClient(mock_credentials)
            client.service = mock_service
            yield client

    def test_get_labels(self, gmail_client):
        """Test fetching Gmail labels."""
        gmail_client.service.users().labels().list().execute.return_value = {
            "labels": [
                {"name": "INBOX", "id": "INBOX"},
                {"name": "keep", "id": "Label_123"},
                {"name": "work", "id": "Label_456"},
            ]
        }

        labels = gmail_client.get_labels()

        assert "INBOX" in labels
        assert "keep" in labels
        assert labels["keep"] == "Label_123"

    def test_get_labels_cached(self, gmail_client):
        """Test that labels are cached."""
        gmail_client.service.users().labels().list().execute.return_value = {
            "labels": [{"name": "INBOX", "id": "INBOX"}]
        }

        # First call
        gmail_client.get_labels()
        # Second call should use cache
        gmail_client.get_labels()

        # Should only call API once
        assert gmail_client.service.users().labels().list().execute.call_count == 1

    def test_verify_label_exists(self, gmail_client):
        """Test verifying a label exists."""
        gmail_client.service.users().labels().list().execute.return_value = {
            "labels": [{"name": "keep", "id": "Label_123"}]
        }

        label_id = gmail_client.verify_label_exists("keep")
        assert label_id == "Label_123"

    def test_verify_label_not_exists(self, gmail_client):
        """Test verifying a non-existent label raises error."""
        gmail_client.service.users().labels().list().execute.return_value = {
            "labels": [{"name": "other", "id": "Label_456"}]
        }

        with pytest.raises(LabelNotFoundError) as exc_info:
            gmail_client.verify_label_exists("keep")

        assert "keep" in str(exc_info.value)

    def test_extract_emails_simple(self, gmail_client):
        """Test extracting simple email addresses."""
        emails = gmail_client._extract_emails("test@example.com")
        assert emails == ["test@example.com"]

    def test_extract_emails_with_name(self, gmail_client):
        """Test extracting emails with display names."""
        emails = gmail_client._extract_emails("Test User <test@example.com>")
        assert emails == ["test@example.com"]

    def test_extract_emails_multiple(self, gmail_client):
        """Test extracting multiple email addresses."""
        emails = gmail_client._extract_emails(
            "User1 <user1@example.com>, User2 <user2@example.com>"
        )
        assert set(emails) == {"user1@example.com", "user2@example.com"}

    def test_extract_emails_normalizes_case(self, gmail_client):
        """Test that extracted emails are lowercase."""
        emails = gmail_client._extract_emails("TEST@EXAMPLE.COM")
        assert emails == ["test@example.com"]

    def test_search_threads(self, gmail_client):
        """Test searching for threads."""
        gmail_client.service.users().threads().list().execute.return_value = {
            "threads": [{"id": "thread1"}, {"id": "thread2"}, {"id": "thread3"}]
        }

        thread_ids = list(
            gmail_client.search_threads(days_threshold=30, keep_label="keep")
        )

        assert thread_ids == ["thread1", "thread2", "thread3"]

    def test_search_threads_with_pagination(self, gmail_client):
        """Test searching threads with pagination."""
        # First page
        gmail_client.service.users().threads().list().execute.side_effect = [
            {"threads": [{"id": "thread1"}], "nextPageToken": "token123"},
            {"threads": [{"id": "thread2"}]},
        ]

        thread_ids = list(
            gmail_client.search_threads(days_threshold=30, keep_label="keep")
        )

        assert thread_ids == ["thread1", "thread2"]

    def test_search_threads_max_results(self, gmail_client):
        """Test searching threads respects max_results."""
        gmail_client.service.users().threads().list().execute.return_value = {
            "threads": [{"id": f"thread{i}"} for i in range(10)],
            "nextPageToken": "more",
        }

        thread_ids = list(
            gmail_client.search_threads(
                days_threshold=30, keep_label="keep", max_results=5
            )
        )

        assert len(thread_ids) == 5
