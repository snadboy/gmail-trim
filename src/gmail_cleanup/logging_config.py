"""Logging configuration using structlog."""

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional

import structlog

# Shared processors used for structlog
_shared_processors = [
    structlog.contextvars.merge_contextvars,
    structlog.stdlib.add_log_level,
    structlog.stdlib.add_logger_name,
    structlog.stdlib.ExtraAdder(),
    structlog.processors.TimeStamper(fmt="iso"),
]

# Default text renderer
_default_renderer = structlog.dev.ConsoleRenderer(colors=sys.stderr.isatty())


def _create_formatter(renderer=None):
    """Create a ProcessorFormatter with the given renderer."""
    if renderer is None:
        renderer = _default_renderer
    return structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=_shared_processors,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            renderer,
        ],
    )


def _setup_initial_logging():
    """Set up basic logging at module load time.

    This ensures structlog uses stdlib logging from the start,
    so loggers created before configure_logging() is called
    will still work properly.
    """
    # Suppress noisy HTTP library logs
    logging.getLogger("googleapiclient.discovery_cache").setLevel(logging.ERROR)
    logging.getLogger("googleapiclient.discovery").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.WARNING)

    # Set up a basic stderr handler
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(_create_formatter())

    # Configure root logger with default DEBUG level (will be filtered by handler)
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)
    root_logger.addHandler(handler)

    # Configure structlog to use stdlib
    structlog.configure(
        processors=_shared_processors + [
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        wrapper_class=structlog.stdlib.BoundLogger,
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=False,
    )


# Set up initial logging at module load time
_setup_initial_logging()


def configure_logging(
    level: str = "INFO",
    log_format: str = "text",
    log_file: Optional[Path] = None,
    max_size: int = 10 * 1024 * 1024,
    backup_count: int = 5,
) -> structlog.BoundLogger:
    """Configure structlog with the specified settings.

    Args:
        level: Logging level (DEBUG, INFO, WARNING, ERROR)
        log_format: Output format ('json' or 'text')
        log_file: Optional file path for logging
        max_size: Max file size before rotation
        backup_count: Number of backup files to keep

    Returns:
        Configured structlog logger
    """
    # Determine log level
    log_level = getattr(logging, level.upper())

    # Determine renderer based on format
    if log_format == "json":
        renderer = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer(colors=sys.stderr.isatty())

    # Create formatter
    formatter = _create_formatter(renderer)

    # Set up handlers
    handlers: list[logging.Handler] = []

    # Console handler (stderr)
    console_handler = logging.StreamHandler(sys.stderr)
    console_handler.setLevel(log_level)
    console_handler.setFormatter(formatter)
    handlers.append(console_handler)

    # File handler if specified
    if log_file:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            log_file,
            maxBytes=max_size,
            backupCount=backup_count,
        )
        file_handler.setLevel(log_level)
        file_handler.setFormatter(formatter)
        handlers.append(file_handler)

    # Reconfigure root logger with new handlers
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)  # Allow all; filter at handler level
    # Remove existing handlers
    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)
    # Add our handlers
    for handler in handlers:
        root_logger.addHandler(handler)

    return structlog.get_logger()


def get_logger(name: Optional[str] = None) -> structlog.BoundLogger:
    """Get a logger instance.

    Args:
        name: Optional logger name for context

    Returns:
        Bound structlog logger
    """
    logger = structlog.get_logger()
    if name:
        logger = logger.bind(component=name)
    return logger
