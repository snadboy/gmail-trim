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
