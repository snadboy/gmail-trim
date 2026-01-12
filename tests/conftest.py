"""Pytest fixtures for gmail-auto-cleanup tests."""

from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from gmail_cleanup.config import Settings
from gmail_cleanup.models import (
    ContactGroup,
    RunStatistics,
    ThreadAddresses,
    ThreadInfo,
    ThreadStatus,
)


@pytest.fixture
def mock_credentials():
    """Create mock Google OAuth credentials."""
    creds = MagicMock()
    creds.valid = True
    creds.expired = False
    creds.refresh_token = "mock_refresh_token"
    return creds


@pytest.fixture
def sample_settings():
    """Create sample settings for testing."""
    return Settings(
        credentials_path=Path("credentials.json"),
        token_path=Path("token.json"),
        days_threshold=30,
        keep_label="keep",
        keeper_groups=["keeper"],
        dry_run=True,
        permanent_delete=False,
        enable_cache=False,  # Disable cache to prevent test interference
    )


@pytest.fixture
def sample_thread_info():
    """Create a sample ThreadInfo for testing."""
    return ThreadInfo(
        id="thread123",
        subject="Test Subject",
        snippet="This is a test email...",
        date=datetime(2024, 1, 1, 12, 0, 0),
        labels=["INBOX"],
        label_names=["INBOX"],
        addresses=ThreadAddresses(
            from_addresses={"sender@example.com"},
            to_addresses={"recipient@example.com"},
        ),
        message_count=1,
        status=ThreadStatus.PENDING,
    )


@pytest.fixture
def sample_contact_group():
    """Create a sample ContactGroup for testing."""
    return ContactGroup(
        resource_name="contactGroups/abc123",
        name="keeper",
        member_emails={"keeper1@example.com", "keeper2@example.com"},
    )


@pytest.fixture
def sample_run_statistics():
    """Create sample RunStatistics for testing."""
    return RunStatistics(
        started_at=datetime(2024, 1, 1, 10, 0, 0),
        completed_at=datetime(2024, 1, 1, 10, 5, 0),
        threads_scanned=100,
        threads_preserved_by_label=10,
        threads_preserved_by_contact=5,
        threads_deleted=80,
        threads_errored=5,
        dry_run=True,
    )


@pytest.fixture
def mock_gmail_service():
    """Create a mock Gmail API service."""
    with patch("gmail_cleanup.gmail_client.build") as mock_build:
        mock_service = MagicMock()
        mock_build.return_value = mock_service
        yield mock_service


@pytest.fixture
def mock_people_service():
    """Create a mock People API service."""
    with patch("gmail_cleanup.contacts_client.build") as mock_build:
        mock_service = MagicMock()
        mock_build.return_value = mock_service
        yield mock_service


@pytest.fixture
def temp_config_file(tmp_path):
    """Create a temporary config file."""
    config_content = """
gmail:
  days_threshold: 14
  keep_label: "preserve"
  batch_size: 50
  max_threads_per_run: 1000

keeper_groups:
  - "important"
  - "family"

behavior:
  dry_run: true
  permanent_delete: false

logging:
  level: "DEBUG"
  format: "json"
"""
    config_file = tmp_path / "config.yaml"
    config_file.write_text(config_content)
    return config_file
