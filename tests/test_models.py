"""Tests for data models."""

from datetime import datetime

import pytest

from gmail_cleanup.models import (
    ContactGroup,
    EmailAddress,
    RunStatistics,
    ThreadAddresses,
    ThreadInfo,
    ThreadStatus,
    is_unrecognized_keep_label,
    parse_keep_days_label,
)


class TestEmailAddress:
    """Tests for EmailAddress model."""

    def test_normalized_lowercase(self):
        """Test that normalized email is lowercase."""
        email = EmailAddress(address="Test@Example.COM")
        assert email.normalized == "test@example.com"

    def test_normalized_strips_whitespace(self):
        """Test that normalized email strips whitespace."""
        email = EmailAddress(address="  test@example.com  ")
        assert email.normalized == "test@example.com"

    def test_with_name(self):
        """Test email with display name."""
        email = EmailAddress(address="test@example.com", name="Test User")
        assert email.address == "test@example.com"
        assert email.name == "Test User"


class TestThreadInfo:
    """Tests for ThreadInfo model."""

    def test_default_status(self):
        """Test that default status is PENDING."""
        thread = ThreadInfo(id="123", date=datetime.now())
        assert thread.status == ThreadStatus.PENDING

    def test_empty_defaults(self):
        """Test that optional fields have correct defaults."""
        thread = ThreadInfo(id="123", date=datetime.now())
        assert thread.subject is None
        assert thread.snippet is None
        assert thread.labels == []
        assert thread.addresses.all_addresses == set()
        assert thread.message_count == 0

    def test_with_addresses(self):
        """Test thread with email addresses."""
        addresses = ThreadAddresses(
            from_addresses={"a@example.com"},
            to_addresses={"b@example.com"},
        )
        thread = ThreadInfo(id="123", date=datetime.now(), addresses=addresses)
        assert thread.addresses.from_addresses == {"a@example.com"}
        assert thread.addresses.to_addresses == {"b@example.com"}
        assert thread.addresses.all_addresses == {"a@example.com", "b@example.com"}


class TestContactGroup:
    """Tests for ContactGroup model."""

    def test_empty_members(self):
        """Test contact group with no members."""
        group = ContactGroup(resource_name="groups/123", name="Test Group")
        assert group.member_emails == set()

    def test_with_members(self):
        """Test contact group with members."""
        members = {"a@example.com", "b@example.com"}
        group = ContactGroup(
            resource_name="groups/123", name="Test Group", member_emails=members
        )
        assert group.member_emails == members


class TestRunStatistics:
    """Tests for RunStatistics model."""

    def test_duration_calculation(self):
        """Test duration calculation."""
        stats = RunStatistics(
            started_at=datetime(2024, 1, 1, 10, 0, 0),
            completed_at=datetime(2024, 1, 1, 10, 5, 30),
        )
        assert stats.duration_seconds == 330.0  # 5 minutes 30 seconds

    def test_duration_not_completed(self):
        """Test duration when not completed."""
        stats = RunStatistics(started_at=datetime.now())
        assert stats.duration_seconds is None

    def test_preserved_total(self):
        """Test total preserved calculation."""
        stats = RunStatistics(
            started_at=datetime.now(),
            threads_preserved_by_label=10,
            threads_preserved_by_label_days=3,
            threads_preserved_by_contact=5,
        )
        assert stats.threads_preserved_total == 18

    def test_default_counters(self):
        """Test that counters default to zero."""
        stats = RunStatistics(started_at=datetime.now())
        assert stats.threads_scanned == 0
        assert stats.threads_preserved_by_label == 0
        assert stats.threads_preserved_by_contact == 0
        assert stats.threads_deleted == 0
        assert stats.threads_errored == 0
        assert stats.dry_run is False


class TestParseKeepDaysLabel:
    """Tests for parse_keep_days_label function."""

    def test_days_suffix(self):
        """Test KEEP_nD format (D for days)."""
        assert parse_keep_days_label("KEEP_7D") == 7
        assert parse_keep_days_label("KEEP_2D") == 2
        assert parse_keep_days_label("KEEP_32D") == 32
        assert parse_keep_days_label("KEEP_365D") == 365

    def test_weeks_suffix(self):
        """Test KEEP_nW format (W for weeks = 7 days)."""
        assert parse_keep_days_label("KEEP_1W") == 7
        assert parse_keep_days_label("KEEP_2W") == 14
        assert parse_keep_days_label("KEEP_4W") == 28
        assert parse_keep_days_label("KEEP_52W") == 364

    def test_months_suffix(self):
        """Test KEEP_nM format (M for months = 30 days)."""
        assert parse_keep_days_label("KEEP_3M") == 90  # 3 * 30
        assert parse_keep_days_label("KEEP_1M") == 30
        assert parse_keep_days_label("KEEP_6M") == 180
        assert parse_keep_days_label("KEEP_12M") == 360

    def test_case_insensitive(self):
        """Test that parsing is case-insensitive."""
        assert parse_keep_days_label("keep_7d") == 7
        assert parse_keep_days_label("Keep_2W") == 14
        assert parse_keep_days_label("KEEP_3m") == 90

    def test_rejected_formats(self):
        """Test that old/invalid formats are rejected."""
        # No underscore - rejected
        assert parse_keep_days_label("KEEP30") is None
        assert parse_keep_days_label("KEEP7") is None
        assert parse_keep_days_label("KEEP60") is None
        assert parse_keep_days_label("KEEP7D") is None
        # No suffix - rejected
        assert parse_keep_days_label("KEEP_30") is None
        assert parse_keep_days_label("KEEP_7") is None
        # Year suffix - rejected
        assert parse_keep_days_label("KEEP_2Y") is None
        assert parse_keep_days_label("KEEP_1Y") is None

    def test_invalid_labels(self):
        """Test that invalid labels return None."""
        assert parse_keep_days_label("KEEP") is None  # Main keep label
        assert parse_keep_days_label("KEEP_") is None  # No number
        assert parse_keep_days_label("KEEP_abc") is None  # Not a number
        assert parse_keep_days_label("KEEP_30X") is None  # Invalid suffix
        assert parse_keep_days_label("INBOX") is None  # Not a KEEP label
        assert parse_keep_days_label("") is None  # Empty

    def test_boundary_values(self):
        """Test boundary values."""
        assert parse_keep_days_label("KEEP_1D") == 1  # Minimum
        assert parse_keep_days_label("KEEP_999D") == 999
        assert parse_keep_days_label("KEEP_121M") == 3630  # Near max
        assert parse_keep_days_label("KEEP_0D") is None  # Zero not allowed


class TestIsUnrecognizedKeepLabel:
    """Tests for is_unrecognized_keep_label function."""

    def test_main_keep_label_not_unrecognized(self):
        """Test that main KEEP label is not flagged."""
        assert is_unrecognized_keep_label("KEEP") is False
        assert is_unrecognized_keep_label("keep") is False

    def test_valid_retention_labels_not_unrecognized(self):
        """Test that valid retention labels are not flagged."""
        assert is_unrecognized_keep_label("KEEP_7D") is False
        assert is_unrecognized_keep_label("KEEP_2W") is False
        assert is_unrecognized_keep_label("KEEP_3M") is False

    def test_old_formats_are_unrecognized(self):
        """Test that old/invalid KEEP formats are flagged."""
        # No underscore
        assert is_unrecognized_keep_label("KEEP30") is True
        assert is_unrecognized_keep_label("KEEP7") is True
        assert is_unrecognized_keep_label("KEEP60") is True
        # No suffix
        assert is_unrecognized_keep_label("KEEP_30") is True
        assert is_unrecognized_keep_label("KEEP_7") is True
        # Year suffix
        assert is_unrecognized_keep_label("KEEP_2Y") is True

    def test_non_keep_labels_not_unrecognized(self):
        """Test that non-KEEP labels are not flagged."""
        assert is_unrecognized_keep_label("INBOX") is False
        assert is_unrecognized_keep_label("IMPORTANT") is False
        assert is_unrecognized_keep_label("KEEPER") is False  # Different label
        assert is_unrecognized_keep_label("") is False
