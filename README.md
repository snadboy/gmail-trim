# Gmail Auto-Cleanup

Automatically clean up Gmail emails based on age and preservation criteria.

## Features

- Delete emails older than a configurable threshold (default: 30 days)
- Preserve emails with a specific Gmail label (e.g., "keep")
- Preserve emails involving contacts from designated Google Contact Groups
- Dry-run mode to preview deletions
- Move to trash or permanently delete
- Structured logging with JSON or text output

## Installation

```bash
# Create virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install the package
pip install -e .

# Or with development dependencies
pip install -e ".[dev]"
```

## Setup

### 1. Create Google Cloud Project

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a new project or select an existing one
3. Enable the Gmail API and People API
4. Configure the OAuth consent screen
5. Create OAuth 2.0 credentials (Desktop application)
6. Download the credentials JSON file

### 2. Authenticate

```bash
gmail-cleanup auth --credentials /path/to/credentials.json --token-output token.json
```

This opens a browser for the OAuth consent flow. After authorization, the token is saved for future use.

## Usage

### Run Cleanup

```bash
# Dry run (preview what would be deleted)
gmail-cleanup run --dry-run

# Live run (move to trash)
gmail-cleanup run

# With custom config
gmail-cleanup run --config config.yaml
```

### Helper Commands

```bash
# Show current configuration
gmail-cleanup config

# List Gmail labels
gmail-cleanup labels

# List contact groups
gmail-cleanup groups
```

## Configuration

Configuration can be set via environment variables or a YAML file.

### Environment Variables

```bash
export GMAIL_CLEANUP_CREDENTIALS_PATH=credentials.json
export GMAIL_CLEANUP_TOKEN_PATH=token.json
export GMAIL_CLEANUP_DAYS_THRESHOLD=30
export GMAIL_CLEANUP_KEEP_LABEL=keep
export GMAIL_CLEANUP_KEEPER_GROUPS=keeper,family
export GMAIL_CLEANUP_DRY_RUN=false
```

See `.env.example` for all available options.

### YAML Configuration

See `config/config.example.yaml` for a complete example.

## How It Works

1. **Search**: Find all emails older than the threshold that don't have the "keep" label
2. **Load Contacts**: Fetch email addresses from configured keeper contact groups
3. **Filter**: For each candidate thread, check if any address belongs to a keeper
4. **Delete**: Move non-preserved threads to trash (or permanently delete if configured)

## Development

```bash
# Install dev dependencies
pip install -e ".[dev]"

# Run tests
pytest

# Run tests with coverage
pytest --cov=gmail_cleanup
```

## License

MIT
