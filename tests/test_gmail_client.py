"""Tests for Gmail client."""

from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from gmail_cleanup.exceptions import LabelNotFoundError
from gmail_cleanup.gmail_client import GmailClient, build_search_query


class TestBuildSearchQuery:
    """Tests for build_search_query function."""

    def test_basic_query(self):
        """Test basic query with only required parameters."""
        query = build_search_query(days_threshold=30, keep_label="keep")
        assert query == "older_than:30d -label:keep -in:trash -in:spam"

    def test_exclude_starred(self):
        """Test query with starred emails excluded."""
        query = build_search_query(
            days_threshold=30, keep_label="keep", exclude_starred=True
        )
        assert "-is:starred" in query
        assert query == "older_than:30d -label:keep -in:trash -in:spam -is:starred"

    def test_exclude_important(self):
        """Test query with important emails excluded."""
        query = build_search_query(
            days_threshold=30, keep_label="keep", exclude_important=True
        )
        assert "-is:important" in query

    def test_exclude_attachments(self):
        """Test query with attachment emails excluded."""
        query = build_search_query(
            days_threshold=30, keep_label="keep", exclude_with_attachments=True
        )
        assert "-has:attachment" in query

    def test_max_email_size(self):
        """Test query with size filter."""
        query = build_search_query(
            days_threshold=30, keep_label="keep", max_email_size="5M"
        )
        assert "smaller:5M" in query

    def test_exclude_labels(self):
        """Test query with additional excluded labels."""
        query = build_search_query(
            days_threshold=30,
            keep_label="keep",
            exclude_labels=["Work", "Projects"],
        )
        assert "-label:Work" in query
        assert "-label:Projects" in query

    def test_exclude_labels_with_spaces(self):
        """Test query with labels containing spaces."""
        query = build_search_query(
            days_threshold=30,
            keep_label="keep",
            exclude_labels=["My Work", "Important Projects"],
        )
        assert '-label:"My Work"' in query
        assert '-label:"Important Projects"' in query

    def test_include_only_labels(self):
        """Test query with include-only labels."""
        query = build_search_query(
            days_threshold=30,
            keep_label="keep",
            include_only_labels=["Newsletters", "Promotions"],
        )
        assert "(label:Newsletters OR label:Promotions)" in query

    def test_include_only_labels_with_spaces(self):
        """Test query with include-only labels containing spaces."""
        query = build_search_query(
            days_threshold=30,
            keep_label="keep",
            include_only_labels=["My Newsletters"],
        )
        assert '(label:"My Newsletters")' in query

    def test_all_filters_combined(self):
        """Test query with all filters enabled."""
        query = build_search_query(
            days_threshold=60,
            keep_label="KEEP",
            exclude_starred=True,
            exclude_important=True,
            exclude_with_attachments=True,
            max_email_size="10M",
            exclude_labels=["Work"],
            include_only_labels=["Newsletters"],
        )
        assert "older_than:60d" in query
        assert "-label:KEEP" in query
        assert "-in:trash" in query
        assert "-in:spam" in query
        assert "-is:starred" in query
        assert "-is:important" in query
        assert "-has:attachment" in query
        assert "smaller:10M" in query
        assert "-label:Work" in query
        assert "(label:Newsletters)" in query

    def test_different_days_threshold(self):
        """Test query with different days threshold."""
        query = build_search_query(days_threshold=90, keep_label="keep")
        assert "older_than:90d" in query

    def test_empty_exclude_labels(self):
        """Test that empty exclude_labels doesn't affect query."""
        query = build_search_query(
            days_threshold=30, keep_label="keep", exclude_labels=[]
        )
        assert query == "older_than:30d -label:keep -in:trash -in:spam"

    def test_empty_include_only_labels(self):
        """Test that empty include_only_labels doesn't affect query."""
        query = build_search_query(
            days_threshold=30, keep_label="keep", include_only_labels=[]
        )
        assert query == "older_than:30d -label:keep -in:trash -in:spam"

    def test_keep_days_labels_single(self):
        """Test compound query with a single KEEP_* label."""
        query = build_search_query(
            days_threshold=30,
            keep_label="KEEP",
            keep_days_labels={"KEEP_7D": 7},
        )
        # Should have OR structure
        assert " OR " in query
        # Base query excludes KEEP_7D
        assert "(older_than:30d -label:KEEP -label:KEEP_7D" in query
        # KEEP_7D specific query
        assert "(older_than:7d label:KEEP_7D" in query

    def test_keep_days_labels_multiple(self):
        """Test compound query with multiple KEEP_* labels."""
        query = build_search_query(
            days_threshold=30,
            keep_label="KEEP",
            keep_days_labels={"KEEP_7D": 7, "KEEP_14D": 14, "KEEP_1M": 30},
        )
        # Should have three OR clauses (base + 3 labels)
        assert query.count(" OR ") == 3
        # Base query excludes all KEEP_* labels
        assert "-label:KEEP_7D" in query
        assert "-label:KEEP_14D" in query
        assert "-label:KEEP_1M" in query
        # Each label has its own age threshold
        assert "older_than:7d label:KEEP_7D" in query
        assert "older_than:14d label:KEEP_14D" in query
        assert "older_than:30d label:KEEP_1M" in query

    def test_keep_days_labels_with_common_exclusions(self):
        """Test that common exclusions apply to all query parts."""
        query = build_search_query(
            days_threshold=30,
            keep_label="KEEP",
            keep_days_labels={"KEEP_7D": 7},
            exclude_starred=True,
        )
        # -is:starred should appear in both parts
        parts = query.split(" OR ")
        assert len(parts) == 2
        for part in parts:
            assert "-in:trash" in part
            assert "-in:spam" in part
            assert "-is:starred" in part

    def test_keep_days_labels_empty_dict(self):
        """Test that empty keep_days_labels behaves like no labels."""
        query = build_search_query(
            days_threshold=30,
            keep_label="KEEP",
            keep_days_labels={},
        )
        # Should be simple query without OR
        assert " OR " not in query
        assert query == "older_than:30d -label:KEEP -in:trash -in:spam"

    def test_keep_days_labels_with_label_spaces(self):
        """Test KEEP_* labels with spaces are quoted."""
        query = build_search_query(
            days_threshold=30,
            keep_label="KEEP",
            keep_days_labels={"KEEP 7D": 7},
        )
        assert '-label:"KEEP 7D"' in query
        assert 'label:"KEEP 7D"' in query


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
