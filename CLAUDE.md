# Gmail Auto-Cleanup - Project Context

> **Important:** Keep this file updated throughout each session.

---

## Repository

- **Local Path:** `/home/snadboy/projects/gm`
- **No remote configured**

---

## Current State

**Branch:** `master`
**Latest Commit:** `e0d4f4b` - Add case-insensitive label lookup via get_label_id()
**Last Updated:** 2026-01-20

---

## Project Overview

Automatically clean up Gmail emails based on age and preservation criteria.

### Features
- Delete emails older than configurable threshold (default: 30 days)
- Preserve emails with specific Gmail labels (e.g., "keep", "KEEP_*")
- Preserve emails from contacts in designated Google Contact Groups
- Dry-run mode to preview deletions
- Thread decision caching for performance
- Structured logging (JSON or text)

---

## CLI Commands

| Command | Description |
|---------|-------------|
| `gmail-cleanup run` | Run the email cleanup process |
| `gmail-cleanup auth` | Authenticate with Google APIs |
| `gmail-cleanup config` | Show effective configuration |
| `gmail-cleanup labels` | List all Gmail labels |
| `gmail-cleanup groups` | List all Google contact groups |

### Key `run` Options
- `--dry-run` - Preview without deleting
- `-d, --days INTEGER` - Minimum days to keep (1-365)
- `-c, --config PATH` - YAML config file
- `-v, --verbose` - DEBUG logging

---

## Project Structure

```
src/gmail_cleanup/
├── __init__.py
├── main.py           # CLI entry point (Typer)
├── config.py         # Pydantic settings
├── models.py         # Data models
├── auth.py           # OAuth authentication
├── gmail_client.py   # Gmail API client
├── contacts_client.py # People API client
├── cleanup_service.py # Main cleanup logic
├── cache.py          # Thread decision caching
├── logging_config.py # Structured logging setup
└── exceptions.py     # Custom exceptions
```

---

## Development

```bash
# Activate venv
source .venv/bin/activate

# Run cleanup (dry-run)
gmail-cleanup run --dry-run

# Run with custom days threshold
gmail-cleanup run --days 60 --dry-run

# Run tests
pytest

# Run with coverage
pytest --cov=gmail_cleanup
```

---

## Recent Commits

| Commit | Description |
|--------|-------------|
| `e0d4f4b` | Add case-insensitive label lookup via get_label_id() |
| `618a64f` | Add --days CLI option to override days_threshold |
| `d448bdd` | Add dynamic KEEP_* label retention and fix file logging |
| `bee21a5` | Add age validation and use latest message date for thread aging |
| `49599c3` | Stricter KEEP label pattern and show protected thread count |
| `2f86546` | Fix case-insensitive group lookup and KEEP label parsing |
| `ee36e00` | Add search filters and thread decision caching |
| `24e44fe` | Initial implementation |

---

## Key Files

- `src/gmail_cleanup/main.py` - CLI entry point
- `src/gmail_cleanup/cleanup_service.py` - Main cleanup logic
- `src/gmail_cleanup/config.py` - Configuration via pydantic-settings
- `config/config.yaml` - YAML configuration
- `.env` - Environment variables (gitignored)

---

## Configuration

Environment variables or YAML config:
- `GMAIL_CLEANUP_DAYS_THRESHOLD` - Days to keep (default: 30)
- `GMAIL_CLEANUP_KEEP_LABEL` - Label to preserve (default: "keep")
- `GMAIL_CLEANUP_KEEPER_GROUPS` - Contact groups to preserve
- `GMAIL_CLEANUP_DRY_RUN` - Preview mode (default: false)

---

## Pending / Next Steps

(Add items as needed)
