"""Tests for configuration module."""

import os
from pathlib import Path

import pytest

from gmail_cleanup.config import Settings, load_config


class TestSettings:
    """Tests for Settings class."""

    def test_default_values(self):
        """Test that default values are set correctly."""
        settings = Settings()

        assert settings.days_threshold == 30
        assert settings.keep_label == "keep"
        assert settings.keeper_groups == ["keeper"]
        assert settings.batch_size == 100
        assert settings.max_threads == 5000
        assert settings.dry_run is False
        assert settings.permanent_delete is False
        assert settings.log_level == "INFO"
        assert settings.log_format == "text"

    def test_env_var_override(self, monkeypatch):
        """Test that environment variables override defaults."""
        monkeypatch.setenv("GMAIL_CLEANUP_DAYS_THRESHOLD", "45")
        monkeypatch.setenv("GMAIL_CLEANUP_KEEP_LABEL", "archive")
        monkeypatch.setenv("GMAIL_CLEANUP_DRY_RUN", "true")
        # pydantic-settings expects JSON format for list types in env vars
        monkeypatch.setenv("GMAIL_CLEANUP_KEEPER_GROUPS", '["family","friends","work"]')

        settings = Settings()

        assert settings.days_threshold == 45
        assert settings.keep_label == "archive"
        assert settings.dry_run is True
        assert settings.keeper_groups == ["family", "friends", "work"]

    def test_keeper_groups_parsing(self):
        """Test parsing of comma-separated keeper groups."""
        settings = Settings(keeper_groups="group1, group2, group3")

        assert settings.keeper_groups == ["group1", "group2", "group3"]

    def test_log_level_validation(self):
        """Test that invalid log levels raise an error."""
        with pytest.raises(ValueError, match="Invalid log level"):
            Settings(log_level="INVALID")

    def test_log_level_case_insensitive(self):
        """Test that log level is case-insensitive."""
        settings = Settings(log_level="debug")
        assert settings.log_level == "DEBUG"

    def test_log_format_validation(self):
        """Test that invalid log formats raise an error."""
        with pytest.raises(ValueError, match="Invalid log format"):
            Settings(log_format="xml")

    def test_days_threshold_bounds(self):
        """Test days_threshold validation bounds."""
        with pytest.raises(ValueError):
            Settings(days_threshold=0)

        with pytest.raises(ValueError):
            Settings(days_threshold=400)

        # Valid bounds
        settings = Settings(days_threshold=1)
        assert settings.days_threshold == 1

        settings = Settings(days_threshold=365)
        assert settings.days_threshold == 365


class TestLoadConfig:
    """Tests for load_config function."""

    def test_load_from_yaml(self, temp_config_file):
        """Test loading configuration from YAML file."""
        settings = load_config(temp_config_file)

        assert settings.days_threshold == 14
        assert settings.keep_label == "preserve"
        assert settings.batch_size == 50
        assert settings.max_threads == 1000
        assert settings.keeper_groups == ["important", "family"]
        assert settings.dry_run is True
        assert settings.log_level == "DEBUG"
        assert settings.log_format == "json"

    def test_load_nonexistent_file(self, tmp_path):
        """Test that nonexistent config file uses defaults."""
        settings = load_config(tmp_path / "nonexistent.yaml")

        # Should use defaults
        assert settings.days_threshold == 30
        assert settings.keep_label == "keep"

    def test_env_overrides_yaml(self, temp_config_file, monkeypatch):
        """Test that environment variables override YAML values."""
        monkeypatch.setenv("GMAIL_CLEANUP_DAYS_THRESHOLD", "60")

        settings = load_config(temp_config_file)

        # Env var should override YAML
        assert settings.days_threshold == 60
        # YAML value should still apply for non-overridden settings
        assert settings.keep_label == "preserve"
