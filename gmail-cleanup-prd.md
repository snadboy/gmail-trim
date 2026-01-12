# Product Requirements Document: Gmail Auto-Cleanup Service

## Project Overview

### Project Name
`gmail-auto-cleanup`

### Purpose
A Python-based service that automatically deletes Gmail emails older than a configurable threshold (default: 30 days) unless they meet specific preservation criteria:
1. The email thread has a specific Gmail label (e.g., "keep")
2. Any email address in the thread (sender, recipients, CC, BCC) belongs to a designated Google Contact Group (e.g., "keeper")

### Target Environment
- Self-hosted Docker container
- Designed for homelab/personal infrastructure deployment
- Scheduled execution via cron or container orchestration

---

## Functional Requirements

### FR-1: Email Search and Filtering
| ID | Requirement |
|----|-------------|
| FR-1.1 | Query Gmail for all emails older than a configurable number of days (default: 30) |
| FR-1.2 | Exclude emails that have a configurable Gmail label (default: "keep") |
| FR-1.3 | Process emails in batches to handle large mailboxes efficiently |
| FR-1.4 | Support dry-run mode that logs what would be deleted without actually deleting |

### FR-2: Contact Group Integration
| ID | Requirement |
|----|-------------|
| FR-2.1 | Retrieve all email addresses from a specified Google Contact Group |
| FR-2.2 | Cache contact group members for the duration of a single run (avoid repeated API calls) |
| FR-2.3 | Support multiple contact groups (configurable list) |
| FR-2.4 | Handle contacts with multiple email addresses |

### FR-3: Thread Analysis
| ID | Requirement |
|----|-------------|
| FR-3.1 | For each candidate thread, extract all email addresses (From, To, CC, BCC) from all messages |
| FR-3.2 | Compare extracted addresses against the keeper contact list |
| FR-3.3 | Preserve entire thread if ANY message contains a keeper address |
| FR-3.4 | Handle edge cases: malformed addresses, empty fields, distribution lists |

### FR-4: Deletion Behavior
| ID | Requirement |
|----|-------------|
| FR-4.1 | Move matching threads to Trash (not permanent delete) |
| FR-4.2 | Support configurable option for permanent deletion (skip trash) |
| FR-4.3 | Implement rate limiting to respect Gmail API quotas |
| FR-4.4 | Track and report deletion statistics per run |

### FR-5: Configuration
| ID | Requirement |
|----|-------------|
| FR-5.1 | All settings configurable via environment variables |
| FR-5.2 | Support configuration file (YAML) as alternative/override |
| FR-5.3 | Validate configuration on startup with clear error messages |

---

## Non-Functional Requirements

### NFR-1: Authentication & Security
| ID | Requirement |
|----|-------------|
| NFR-1.1 | Use OAuth 2.0 for Google API authentication |
| NFR-1.2 | Support credential file path via environment variable |
| NFR-1.3 | Implement automatic token refresh |
| NFR-1.4 | Store refresh tokens securely (file with restricted permissions) |
| NFR-1.5 | Never log sensitive credential information |

### NFR-2: Reliability
| ID | Requirement |
|----|-------------|
| NFR-2.1 | Implement exponential backoff for API rate limits |
| NFR-2.2 | Resume capability: track progress to handle interruptions |
| NFR-2.3 | Transaction safety: never partially process a thread |
| NFR-2.4 | Maximum runtime limit with graceful shutdown |

### NFR-3: Observability
| ID | Requirement |
|----|-------------|
| NFR-3.1 | File-based logging with configurable log level |
| NFR-3.2 | Structured JSON log format option for log aggregation |
| NFR-3.3 | Log rotation support (configurable size/count) |
| NFR-3.4 | Summary statistics logged at end of each run |
| NFR-3.5 | Optional webhook notification on completion/failure |

### NFR-4: Performance
| ID | Requirement |
|----|-------------|
| NFR-4.1 | Process at least 1000 threads per run without timeout |
| NFR-4.2 | Batch API requests where possible |
| NFR-4.3 | Memory efficient: stream results, don't load all threads into memory |

---

## Technical Architecture

### Technology Stack
```
Language:        Python 3.11+
Framework:       None (standalone script/service)
API Client:      google-api-python-client
OAuth:           google-auth-oauthlib, google-auth
Configuration:   pydantic-settings
Logging:         structlog (for structured logging)
CLI:             typer (for command-line interface)
Testing:         pytest, pytest-mock
```

### Project Structure
```
gmail-auto-cleanup/
├── src/
│   └── gmail_cleanup/
│       ├── __init__.py
│       ├── main.py              # Entry point and CLI
│       ├── config.py            # Configuration management
│       ├── auth.py              # OAuth2 authentication handling
│       ├── gmail_client.py      # Gmail API wrapper
│       ├── contacts_client.py   # People API wrapper
│       ├── cleanup_service.py   # Core business logic
│       ├── models.py            # Data models (Pydantic)
│       └── logging_config.py    # Logging setup
├── tests/
│   ├── __init__.py
│   ├── conftest.py              # Pytest fixtures
│   ├── test_cleanup_service.py
│   ├── test_gmail_client.py
│   ├── test_contacts_client.py
│   └── test_config.py
├── config/
│   └── config.example.yaml      # Example configuration
├── .github/
│   └── workflows/
│       └── docker-build.yml     # Docker image build on main
├── Dockerfile
├── docker-compose.yml
├── pyproject.toml
├── README.md
└── .env.example
```

### Component Diagram
```
┌─────────────────────────────────────────────────────────────────┐
│                        gmail-auto-cleanup                        │
├─────────────────────────────────────────────────────────────────┤
│  ┌─────────────┐                                                │
│  │    CLI      │  typer-based command interface                 │
│  │   (main)    │  - run, dry-run, auth, status                  │
│  └──────┬──────┘                                                │
│         │                                                       │
│  ┌──────▼──────┐                                                │
│  │  Cleanup    │  Orchestrates the cleanup process              │
│  │  Service    │  - Coordinates Gmail + Contacts clients        │
│  └──────┬──────┘                                                │
│         │                                                       │
│  ┌──────┴──────────────────┐                                    │
│  │                         │                                    │
│  ▼                         ▼                                    │
│  ┌─────────────┐    ┌─────────────┐                             │
│  │   Gmail     │    │  Contacts   │                             │
│  │   Client    │    │   Client    │                             │
│  └──────┬──────┘    └──────┬──────┘                             │
│         │                  │                                    │
│  ┌──────┴──────────────────┴──────┐                             │
│  │         Auth Module            │                             │
│  │   OAuth2 token management      │                             │
│  └────────────────────────────────┘                             │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
                    ┌─────────────────┐
                    │   Google APIs   │
                    │ - Gmail API v1  │
                    │ - People API v1 │
                    └─────────────────┘
```

---

## API Integration Details

### Gmail API
**Scopes Required:**
- `https://www.googleapis.com/auth/gmail.modify` (read + trash)
- `https://www.googleapis.com/auth/gmail.readonly` (for dry-run only mode)

**Key Endpoints:**
| Operation | Endpoint | Purpose |
|-----------|----------|---------|
| Search | `users.messages.list` | Find messages matching criteria |
| Get Thread | `users.threads.get` | Retrieve full thread with all messages |
| Trash Thread | `users.threads.trash` | Move thread to trash |
| Delete Thread | `users.threads.delete` | Permanently delete (optional) |
| Get Labels | `users.labels.list` | Verify "keep" label exists |

**Search Query Construction:**
```
older_than:{days}d -label:{keep_label} -in:trash -in:spam
```

### People API (Contacts)
**Scopes Required:**
- `https://www.googleapis.com/auth/contacts.readonly`

**Key Endpoints:**
| Operation | Endpoint | Purpose |
|-----------|----------|---------|
| List Groups | `contactGroups.list` | Find keeper group resource name |
| Get Group | `contactGroups.get` | Get group with member resource names |
| Get People | `people.getBatchGet` | Batch fetch contact details |

**Contact Group Flow:**
1. List all contact groups to find group by name
2. Get group to retrieve member resource names
3. Batch get member details to extract email addresses

---

## Configuration Schema

### Environment Variables
```bash
# Required
GMAIL_CLEANUP_CREDENTIALS_PATH=/path/to/credentials.json
GMAIL_CLEANUP_TOKEN_PATH=/path/to/token.json

# Optional with defaults
GMAIL_CLEANUP_DAYS_THRESHOLD=30
GMAIL_CLEANUP_KEEP_LABEL=keep
GMAIL_CLEANUP_KEEPER_GROUPS=keeper
GMAIL_CLEANUP_DRY_RUN=false
GMAIL_CLEANUP_PERMANENT_DELETE=false
GMAIL_CLEANUP_BATCH_SIZE=100
GMAIL_CLEANUP_MAX_THREADS=5000
GMAIL_CLEANUP_LOG_LEVEL=INFO
GMAIL_CLEANUP_LOG_FORMAT=json
GMAIL_CLEANUP_LOG_FILE=/var/log/gmail-cleanup/cleanup.log
GMAIL_CLEANUP_LOG_MAX_SIZE=10485760
GMAIL_CLEANUP_LOG_BACKUP_COUNT=5
GMAIL_CLEANUP_WEBHOOK_URL=
GMAIL_CLEANUP_MAX_RUNTIME_SECONDS=3600
```

### Configuration File (config.yaml)
```yaml
# Gmail settings
gmail:
  days_threshold: 30
  keep_label: "keep"
  batch_size: 100
  max_threads_per_run: 5000

# Contact groups to check (any address in these groups protects the thread)
keeper_groups:
  - "keeper"
  - "family"
  - "work-important"

# Behavior
behavior:
  dry_run: false
  permanent_delete: false
  max_runtime_seconds: 3600

# Logging
logging:
  level: "INFO"
  format: "json"  # or "text"
  file: "/var/log/gmail-cleanup/cleanup.log"
  max_size_bytes: 10485760
  backup_count: 5

# Notifications (optional)
notifications:
  webhook_url: ""
  notify_on_success: true
  notify_on_failure: true
```

### Pydantic Settings Model
```python
from pydantic_settings import BaseSettings
from pydantic import Field
from typing import List, Optional

class Settings(BaseSettings):
    # Credentials
    credentials_path: str = Field(..., env="GMAIL_CLEANUP_CREDENTIALS_PATH")
    token_path: str = Field("token.json", env="GMAIL_CLEANUP_TOKEN_PATH")
    
    # Gmail settings
    days_threshold: int = Field(30, ge=1, le=365)
    keep_label: str = Field("keep")
    batch_size: int = Field(100, ge=10, le=500)
    max_threads: int = Field(5000, ge=100)
    
    # Keeper groups
    keeper_groups: List[str] = Field(default_factory=lambda: ["keeper"])
    
    # Behavior
    dry_run: bool = Field(False)
    permanent_delete: bool = Field(False)
    max_runtime_seconds: int = Field(3600)
    
    # Logging
    log_level: str = Field("INFO")
    log_format: str = Field("json")
    log_file: Optional[str] = Field(None)
    log_max_size: int = Field(10 * 1024 * 1024)
    log_backup_count: int = Field(5)
    
    # Notifications
    webhook_url: Optional[str] = Field(None)
    
    class Config:
        env_prefix = "GMAIL_CLEANUP_"
        env_file = ".env"
```

---

## CLI Interface

### Commands
```bash
# Run cleanup (default command)
gmail-cleanup run [OPTIONS]
  --dry-run / --no-dry-run     Override dry_run setting
  --config PATH                 Path to config file
  --verbose / -v               Increase log verbosity

# Initial authentication setup
gmail-cleanup auth [OPTIONS]
  --credentials PATH           Path to OAuth credentials JSON
  --token-output PATH          Where to save the token

# Show current configuration
gmail-cleanup config
  --validate                   Validate and show effective config

# Show statistics from last run
gmail-cleanup status
  --last N                     Show last N runs (default: 1)

# List available labels (helper)
gmail-cleanup labels

# List contact groups (helper)
gmail-cleanup groups
```

### Example Usage
```bash
# First-time setup
gmail-cleanup auth --credentials ./client_secret.json --token-output ./token.json

# Dry run to see what would be deleted
gmail-cleanup run --dry-run --verbose

# Production run
gmail-cleanup run

# Run with custom config
gmail-cleanup run --config /etc/gmail-cleanup/config.yaml
```

---

## Data Models

### Core Models
```python
from pydantic import BaseModel, EmailStr
from datetime import datetime
from typing import List, Optional, Set
from enum import Enum

class ThreadStatus(str, Enum):
    PENDING = "pending"
    PRESERVED_BY_LABEL = "preserved_by_label"
    PRESERVED_BY_CONTACT = "preserved_by_contact"
    DELETED = "deleted"
    ERROR = "error"

class EmailAddress(BaseModel):
    """Represents an email address extracted from a message."""
    address: str
    name: Optional[str] = None
    
    @property
    def normalized(self) -> str:
        """Lowercase, stripped email for comparison."""
        return self.address.lower().strip()

class ThreadInfo(BaseModel):
    """Information about a Gmail thread."""
    id: str
    subject: Optional[str] = None
    snippet: Optional[str] = None
    date: datetime
    labels: List[str] = []
    addresses: Set[str] = set()  # All normalized addresses in thread
    message_count: int = 0
    status: ThreadStatus = ThreadStatus.PENDING

class ContactGroup(BaseModel):
    """A Google Contact Group with its members."""
    resource_name: str
    name: str
    member_emails: Set[str] = set()

class RunStatistics(BaseModel):
    """Statistics for a cleanup run."""
    started_at: datetime
    completed_at: Optional[datetime] = None
    threads_scanned: int = 0
    threads_preserved_by_label: int = 0
    threads_preserved_by_contact: int = 0
    threads_deleted: int = 0
    threads_errored: int = 0
    dry_run: bool = False
    
    @property
    def duration_seconds(self) -> Optional[float]:
        if self.completed_at:
            return (self.completed_at - self.started_at).total_seconds()
        return None

class WebhookPayload(BaseModel):
    """Payload for completion webhook."""
    status: str  # "success" or "failure"
    statistics: RunStatistics
    error_message: Optional[str] = None
```

---

## Error Handling

### Exception Hierarchy
```python
class GmailCleanupError(Exception):
    """Base exception for gmail-cleanup."""
    pass

class ConfigurationError(GmailCleanupError):
    """Invalid or missing configuration."""
    pass

class AuthenticationError(GmailCleanupError):
    """OAuth authentication failed."""
    pass

class TokenExpiredError(AuthenticationError):
    """Token expired and refresh failed."""
    pass

class RateLimitError(GmailCleanupError):
    """API rate limit exceeded."""
    def __init__(self, retry_after: Optional[int] = None):
        self.retry_after = retry_after
        super().__init__(f"Rate limit exceeded. Retry after: {retry_after}s")

class LabelNotFoundError(GmailCleanupError):
    """Specified keep label doesn't exist."""
    pass

class ContactGroupNotFoundError(GmailCleanupError):
    """Specified contact group doesn't exist."""
    pass
```

### Retry Strategy
```python
# Exponential backoff configuration
RETRY_CONFIG = {
    "max_attempts": 5,
    "base_delay_seconds": 1,
    "max_delay_seconds": 60,
    "exponential_base": 2,
    "retryable_status_codes": [429, 500, 502, 503, 504],
}
```

---

## Logging Specification

### Log Events
| Event | Level | Fields |
|-------|-------|--------|
| startup | INFO | config_summary, version |
| auth_success | INFO | email_address |
| auth_failure | ERROR | error_type, message |
| contact_group_loaded | INFO | group_name, member_count |
| contact_group_not_found | WARNING | group_name |
| search_started | INFO | query, batch_size |
| thread_scanned | DEBUG | thread_id, subject_preview, address_count |
| thread_preserved | INFO | thread_id, reason, matching_address? |
| thread_deleted | INFO | thread_id, subject_preview |
| thread_error | ERROR | thread_id, error_type, message |
| batch_complete | INFO | processed, preserved, deleted, errors |
| rate_limited | WARNING | retry_after, attempt |
| run_complete | INFO | statistics |
| webhook_sent | DEBUG | url, status_code |
| webhook_failed | WARNING | url, error |

### Example Log Output (JSON)
```json
{
  "timestamp": "2024-01-15T10:30:45.123Z",
  "level": "INFO",
  "event": "thread_deleted",
  "thread_id": "18d1234abc",
  "subject_preview": "Weekly Newsletter...",
  "age_days": 45,
  "run_id": "run_20240115_103000"
}
```

---

## Docker Deployment

### Dockerfile
```dockerfile
FROM python:3.11-slim

WORKDIR /app

# Install dependencies
COPY pyproject.toml ./
RUN pip install --no-cache-dir .

# Copy application
COPY src/ ./src/

# Create non-root user
RUN useradd -m -u 1000 cleanup && \
    mkdir -p /var/log/gmail-cleanup && \
    chown cleanup:cleanup /var/log/gmail-cleanup

USER cleanup

# Default command
ENTRYPOINT ["gmail-cleanup"]
CMD ["run"]
```

### docker-compose.yml
```yaml
version: "3.8"

services:
  gmail-cleanup:
    build: .
    image: gmail-auto-cleanup:latest
    container_name: gmail-cleanup
    restart: "no"  # Runs once per invocation
    environment:
      - GMAIL_CLEANUP_CREDENTIALS_PATH=/config/credentials.json
      - GMAIL_CLEANUP_TOKEN_PATH=/config/token.json
      - GMAIL_CLEANUP_LOG_FILE=/logs/cleanup.log
      - GMAIL_CLEANUP_LOG_FORMAT=json
    volumes:
      - ./config:/config:ro
      - ./logs:/logs
    # For initial auth, run interactively:
    # docker-compose run --rm gmail-cleanup auth
```

### Scheduling (cron example)
```bash
# Run daily at 3 AM
0 3 * * * docker-compose -f /path/to/docker-compose.yml run --rm gmail-cleanup run >> /var/log/gmail-cleanup-cron.log 2>&1
```

---

## GitHub Actions Workflow

### .github/workflows/docker-build.yml
```yaml
name: Build and Push Docker Image

on:
  push:
    branches: [main]
  pull_request:
    branches: [main]

env:
  REGISTRY: ghcr.io
  IMAGE_NAME: ${{ github.repository }}

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.11"
      - name: Install dependencies
        run: |
          pip install -e ".[dev]"
      - name: Run tests
        run: pytest --cov=gmail_cleanup --cov-report=xml
      - name: Upload coverage
        uses: codecov/codecov-action@v3

  build:
    needs: test
    runs-on: ubuntu-latest
    if: github.event_name == 'push' && github.ref == 'refs/heads/main'
    permissions:
      contents: read
      packages: write
    steps:
      - uses: actions/checkout@v4
      
      - name: Log in to Container Registry
        uses: docker/login-action@v3
        with:
          registry: ${{ env.REGISTRY }}
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}
      
      - name: Extract metadata
        id: meta
        uses: docker/metadata-action@v5
        with:
          images: ${{ env.REGISTRY }}/${{ env.IMAGE_NAME }}
          tags: |
            type=sha
            type=raw,value=latest
      
      - name: Build and push
        uses: docker/build-push-action@v5
        with:
          context: .
          push: true
          tags: ${{ steps.meta.outputs.tags }}
          labels: ${{ steps.meta.outputs.labels }}
```

---

## Testing Requirements

### Unit Tests
| Area | Coverage Requirements |
|------|----------------------|
| config.py | Config loading, validation, defaults, env override |
| auth.py | Token refresh logic, credential loading |
| gmail_client.py | Query construction, response parsing, batch handling |
| contacts_client.py | Group lookup, email extraction, caching |
| cleanup_service.py | Preservation logic, address matching, statistics |
| models.py | Validation, normalization, serialization |

### Integration Tests
| Test | Description |
|------|-------------|
| Full dry-run | End-to-end with mocked API responses |
| Auth flow | OAuth consent and token storage |
| Large mailbox simulation | Performance with 1000+ threads |
| Rate limit handling | Proper backoff and retry |

### Test Fixtures
```python
# conftest.py fixtures needed
- mock_gmail_service
- mock_people_service  
- sample_thread_response
- sample_contact_group
- sample_credentials
- temp_config_file
```

---

## Security Considerations

1. **Credential Storage**: Token file must have 600 permissions
2. **Secrets in Logs**: Never log token values, only metadata
3. **Container Security**: Run as non-root user
4. **API Scopes**: Request minimum necessary scopes
5. **Webhook Security**: Support for webhook signing (optional)

---

## Future Enhancements (Out of Scope for V1)

- [ ] Web UI for configuration and monitoring
- [ ] Support for multiple Gmail accounts
- [ ] Custom filter rules (beyond label/contact)
- [ ] Prometheus metrics endpoint
- [ ] Email digest of cleanup summary
- [ ] Undo/restore recently deleted threads
- [ ] Calendar-based scheduling (don't run during certain hours)

---

## Acceptance Criteria

### MVP Checklist
- [ ] Successfully authenticates with Gmail and People APIs
- [ ] Finds and caches keeper contact group emails
- [ ] Searches for emails older than threshold without keep label
- [ ] Correctly identifies threads with keeper addresses
- [ ] Dry-run mode shows what would be deleted
- [ ] Production mode moves threads to trash
- [ ] Logs all actions in structured format
- [ ] Runs successfully in Docker container
- [ ] Handles API rate limits gracefully
- [ ] All unit tests pass with >80% coverage

### Definition of Done
- [ ] Code reviewed and merged to main
- [ ] Docker image builds and publishes via GitHub Actions
- [ ] README with setup instructions
- [ ] Example configuration files provided
- [ ] Successfully tested on real Gmail account (dry-run + limited live run)
