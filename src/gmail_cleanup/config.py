"""Configuration management for gmail-auto-cleanup."""

import os
from pathlib import Path
from typing import Any, List, Optional, Tuple, Type

import yaml
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict


class YamlConfigSettingsSource(PydanticBaseSettingsSource):
    """Custom settings source that reads from a YAML config file."""

    def __init__(self, settings_cls: Type[BaseSettings], yaml_file: Optional[Path] = None):
        super().__init__(settings_cls)
        self.yaml_file = yaml_file
        self._yaml_data: Optional[dict] = None

    def _load_yaml(self) -> dict:
        """Load and flatten YAML config."""
        if self._yaml_data is not None:
            return self._yaml_data

        if not self.yaml_file or not self.yaml_file.exists():
            self._yaml_data = {}
            return self._yaml_data

        with open(self.yaml_file) as f:
            raw = yaml.safe_load(f)

        self._yaml_data = _flatten_yaml_config(raw) if raw else {}
        return self._yaml_data

    def get_field_value(self, field: Any, field_name: str) -> Tuple[Any, str, bool]:
        """Get field value from YAML config."""
        yaml_data = self._load_yaml()
        value = yaml_data.get(field_name)
        return value, field_name, False

    def __call__(self) -> dict[str, Any]:
        """Return all YAML config values."""
        return self._load_yaml()


# Module-level variable to pass YAML file path to settings_customise_sources
_yaml_config_path: Optional[Path] = None


class Settings(BaseSettings):
    """Application settings loaded from environment variables and/or config file."""

    model_config = SettingsConfigDict(
        env_prefix="GMAIL_CLEANUP_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: Type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> Tuple[PydanticBaseSettingsSource, ...]:
        """Customize the settings sources priority.

        Priority (highest to lowest):
        1. Init kwargs (passed to Settings())
        2. Environment variables
        3. .env file
        4. YAML config file
        5. Field defaults
        """
        global _yaml_config_path
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            YamlConfigSettingsSource(settings_cls, _yaml_config_path),
            file_secret_settings,
        )

    # Credentials
    credentials_path: Path = Field(
        default=Path("credentials.json"),
        description="Path to OAuth client credentials JSON file",
    )
    token_path: Path = Field(
        default=Path("token.json"),
        description="Path to store/load OAuth token",
    )

    # Gmail settings
    days_threshold: int = Field(
        default=30,
        ge=1,
        le=365,
        description="Delete emails older than this many days",
    )
    keep_label: str = Field(
        default="keep",
        description="Gmail label that preserves emails from deletion",
    )
    batch_size: int = Field(
        default=100,
        ge=10,
        le=500,
        description="Number of threads to process per batch",
    )
    max_threads: int = Field(
        default=5000,
        ge=100,
        description="Maximum threads to process per run",
    )

    # Search filters (all default to OFF - user must explicitly enable)
    exclude_starred: bool = Field(
        default=False,
        description="Exclude starred emails from cleanup",
    )
    exclude_important: bool = Field(
        default=False,
        description="Exclude emails marked as important",
    )
    exclude_with_attachments: bool = Field(
        default=False,
        description="Exclude emails with attachments",
    )
    max_email_size: Optional[str] = Field(
        default=None,
        description="Only process emails smaller than this (e.g., '5M', '500K')",
    )
    exclude_labels: List[str] = Field(
        default_factory=list,
        description="Additional labels to exclude from cleanup",
    )
    include_only_labels: List[str] = Field(
        default_factory=list,
        description="If set, only process emails with these labels",
    )

    # Caching
    enable_cache: bool = Field(
        default=True,
        description="Enable thread decision caching for faster subsequent runs",
    )
    cache_path: Optional[Path] = Field(
        default=None,
        description="Path to cache database (default: alongside token.json)",
    )
    cache_prune_days: int = Field(
        default=90,
        ge=1,
        le=365,
        description="Remove cache entries older than this many days",
    )

    # Keeper groups (comma-separated in env var)
    keeper_groups: List[str] = Field(
        default_factory=lambda: ["keeper"],
        description="Contact groups whose members' emails are preserved",
    )

    # Behavior
    dry_run: bool = Field(
        default=False,
        description="Log what would be deleted without actually deleting",
    )
    permanent_delete: bool = Field(
        default=False,
        description="Permanently delete instead of moving to trash",
    )
    max_runtime_seconds: int = Field(
        default=3600,
        description="Maximum runtime before graceful shutdown",
    )

    # Logging
    log_level: str = Field(
        default="INFO",
        description="Logging level (DEBUG, INFO, WARNING, ERROR)",
    )
    log_format: str = Field(
        default="text",
        description="Log format: 'json' or 'text'",
    )
    log_file: Optional[Path] = Field(
        default=None,
        description="Log file path (logs to stderr if not set)",
    )
    log_max_size: int = Field(
        default=10 * 1024 * 1024,
        description="Max log file size in bytes before rotation",
    )
    log_backup_count: int = Field(
        default=5,
        description="Number of backup log files to keep",
    )

    # Notifications
    webhook_url: Optional[str] = Field(
        default=None,
        description="Webhook URL for completion notifications",
    )

    @field_validator("keeper_groups", "exclude_labels", "include_only_labels", mode="before")
    @classmethod
    def parse_comma_separated_list(cls, v):
        """Parse comma-separated string into list."""
        if isinstance(v, str):
            return [item.strip() for item in v.split(",") if item.strip()]
        return v

    @field_validator("max_email_size")
    @classmethod
    def validate_email_size(cls, v):
        """Validate email size format (e.g., '5M', '500K')."""
        import re
        if v is None:
            return v
        if not re.match(r"^\d+[KkMm]?$", v):
            raise ValueError(
                f"Invalid size format: {v}. Use format like '5M', '500K', or '1000000'"
            )
        return v

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, v):
        """Validate log level."""
        valid_levels = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        v_upper = v.upper()
        if v_upper not in valid_levels:
            raise ValueError(f"Invalid log level: {v}. Must be one of {valid_levels}")
        return v_upper

    @field_validator("log_format")
    @classmethod
    def validate_log_format(cls, v):
        """Validate log format."""
        v_lower = v.lower()
        if v_lower not in {"json", "text"}:
            raise ValueError(f"Invalid log format: {v}. Must be 'json' or 'text'")
        return v_lower


def load_config(config_path: Optional[Path] = None) -> Settings:
    """Load configuration from environment and optional YAML file.

    Priority (highest to lowest):
    1. Environment variables
    2. .env file
    3. YAML config file
    4. Field defaults
    """
    global _yaml_config_path
    _yaml_config_path = config_path
    try:
        return Settings()
    finally:
        _yaml_config_path = None


def _flatten_yaml_config(raw: dict) -> dict:
    """Flatten nested YAML config to flat dict matching Settings fields."""
    flat = {}

    # Gmail settings
    if "gmail" in raw:
        gmail = raw["gmail"]
        if "days_threshold" in gmail:
            flat["days_threshold"] = gmail["days_threshold"]
        if "keep_label" in gmail:
            flat["keep_label"] = gmail["keep_label"]
        if "batch_size" in gmail:
            flat["batch_size"] = gmail["batch_size"]
        if "max_threads_per_run" in gmail:
            flat["max_threads"] = gmail["max_threads_per_run"]

    # Search filters
    if "filters" in raw:
        filters = raw["filters"]
        if "exclude_starred" in filters:
            flat["exclude_starred"] = filters["exclude_starred"]
        if "exclude_important" in filters:
            flat["exclude_important"] = filters["exclude_important"]
        if "exclude_with_attachments" in filters:
            flat["exclude_with_attachments"] = filters["exclude_with_attachments"]
        if "max_email_size" in filters:
            flat["max_email_size"] = filters["max_email_size"]
        if "exclude_labels" in filters:
            flat["exclude_labels"] = filters["exclude_labels"]
        if "include_only_labels" in filters:
            flat["include_only_labels"] = filters["include_only_labels"]

    # Cache settings
    if "cache" in raw:
        cache = raw["cache"]
        if "enabled" in cache:
            flat["enable_cache"] = cache["enabled"]
        if "path" in cache:
            flat["cache_path"] = cache["path"]
        if "prune_days" in cache:
            flat["cache_prune_days"] = cache["prune_days"]

    # Keeper groups
    if "keeper_groups" in raw:
        flat["keeper_groups"] = raw["keeper_groups"]

    # Behavior
    if "behavior" in raw:
        behavior = raw["behavior"]
        if "dry_run" in behavior:
            flat["dry_run"] = behavior["dry_run"]
        if "permanent_delete" in behavior:
            flat["permanent_delete"] = behavior["permanent_delete"]
        if "max_runtime_seconds" in behavior:
            flat["max_runtime_seconds"] = behavior["max_runtime_seconds"]

    # Logging
    if "logging" in raw:
        logging = raw["logging"]
        if "level" in logging:
            flat["log_level"] = logging["level"]
        if "format" in logging:
            flat["log_format"] = logging["format"]
        if "file" in logging:
            flat["log_file"] = logging["file"]
        if "max_size_bytes" in logging:
            flat["log_max_size"] = logging["max_size_bytes"]
        if "backup_count" in logging:
            flat["log_backup_count"] = logging["backup_count"]

    # Notifications
    if "notifications" in raw:
        notifications = raw["notifications"]
        if "webhook_url" in notifications:
            flat["webhook_url"] = notifications["webhook_url"]

    return flat
