# Gmail Auto-Cleanup Project Status

**Last Updated:** 2026-01-13

## Current State

### Completed
- Initial implementation of core cleanup service
- Gmail client with label caching and retry logic
- Contacts client for keeper email groups (fetches ALL email addresses per contact)
- Thread processing with KEEP and KEEP_nD/W/M label support
- Dry-run mode
- Basic search query: `older_than:{days}d -label:{keep_label} -in:trash -in:spam`

- **Phase 1: Pre-Exclude Search Filters** (2026-01-12)
  - Added `build_search_query()` function with all filter options
  - New Settings fields: `exclude_starred`, `exclude_important`, `exclude_with_attachments`, `max_email_size`, `exclude_labels`, `include_only_labels`
  - All filters default to OFF (user must explicitly enable)
  - Full test coverage (13 new tests)

- **Phase 2: Thread Decision Cache** (2026-01-12)
  - SQLite-based cache for thread decisions (`src/gmail_cleanup/cache.py`)
  - Cache stores "keep" decisions to skip re-processing on subsequent runs
  - Automatic invalidation when keeper contacts or KEEP_* labels change
  - Expired retention (KEEP_nnn) detection and invalidation
  - Cache settings: `enable_cache`, `cache_path`, `cache_prune_days`
  - Full test coverage

- **Bug Fixes & Improvements** (2026-01-12)
  - Case-insensitive contact group lookup ("keeper" finds "KEEPER")
  - Stricter KEEP label pattern: only KEEP_nD, KEEP_nW, KEEP_nM accepted
  - Warning logged for unrecognized KEEP* labels (e.g., KEEP60, KEEP_2Y)
  - Show KEEP-protected thread count at startup ("Threads protected by KEEP label: 500+")

- **Age Validation Fix** (2026-01-12)
  - Thread age now uses LATEST message date (not first message)
  - Prevents deleting threads with recent replies
  - Threads newer than threshold are skipped with warning

- **Dynamic KEEP_* Label Retention** (2026-01-13)
  - KEEP_nD/W/M labels now provide ABSOLUTE retention from email date
  - KEEP_7D = delete on day 8 (not day 31 as before)
  - KEEP_1M = delete on day 31 (not day 61)
  - Dynamically discovers KEEP_* labels at startup
  - Builds compound OR query with per-label age thresholds:
    ```
    (older_than:30d -label:KEEP -label:KEEP_7D ...)
    OR (older_than:7d label:KEEP_7D)
    OR (older_than:180d label:KEEP_6M)
    ```

- **File Logging Fix** (2026-01-13)
  - Structured logs now write to configured log file
  - Fixed structlog to route through stdlib handlers
  - Log file shows: subject, thread_id, from_addresses, labels for each action
  - Rotating file handler: 10MB max, 5 backups

- **Production Runs** (2026-01-13)
  - Multiple cleanup runs executed successfully
  - ~17,000+ threads trashed across sessions
  - Cache working effectively (4,800+ cached keeps)

### In Progress
- None

## KEEP Label Patterns

### Accepted Formats
| Format | Example | Days | Description |
|--------|---------|------|-------------|
| `KEEP` | `KEEP` | Forever | Main keep label (excluded from search) |
| `KEEP_nD` | `KEEP_7D` | 7 | Days - absolute retention |
| `KEEP_nW` | `KEEP_2W` | 14 | Weeks (×7) - absolute retention |
| `KEEP_nM` | `KEEP_3M` | 90 | Months (×30) - absolute retention |

### Retention Behavior (Changed 2026-01-13)
- **Old behavior**: KEEP_7D kept emails until 30 days + 7 days = 37 days
- **New behavior**: KEEP_7D keeps emails for exactly 7 days (deleted on day 8)
- If multiple KEEP_* labels, longest retention wins
- KEEP label and keeper contacts still override KEEP_* labels

### Rejected Formats (logs warning)
- `KEEP60`, `KEEP7` - missing underscore
- `KEEP_30` - missing time unit suffix
- `KEEP_2Y` - year suffix not supported

## Commits (Latest Session)

```
d448bdd Add dynamic KEEP_* label retention and fix file logging
bee21a5 Add age validation and use latest message date for thread aging
7a340a2 Update PROJECT-STATUS.md with session notes
49599c3 Stricter KEEP label pattern and show protected thread count
2f86546 Fix case-insensitive group lookup and KEEP label parsing
ee36e00 Add search filters and thread decision caching
24e44fe Initial implementation of gmail-auto-cleanup
```

## Test Coverage

- 101 tests passing
- Tests cover: cache, cleanup_service, config, contacts_client, gmail_client, models

## Next Steps

1. [x] Review and approve filter rationale
2. [x] Decide which Phase 1 filters to implement (all, defaults OFF)
3. [x] Update `Settings` class with new filter options
4. [x] Implement `build_search_query()` function with exclusions
5. [x] Add tests for query building
6. [x] Implement Phase 2 SQLite cache
7. [x] Add cache invalidation logic
8. [x] Test end-to-end with real Gmail account (dry run successful)
9. [x] Run actual cleanup (multiple runs, ~17,000+ threads deleted)
10. [x] Fix KEEP_* retention to be absolute (not additive)
11. [x] Fix file logging to capture structured logs
12. [ ] (Future) Phase 3: Gmail History API for incremental processing

## Key Decisions Made

1. **Default filter settings** - ALL filters OFF by default. User must explicitly enable.
2. **Category filtering** - NOT implementing. Labels and keeper contact groups are the prime directive.
3. **Cache storage location** - Config directory (alongside token.json)
4. **KEEP label format** - Strict format: KEEP_nD/W/M only. Old formats rejected with warning.
5. **KEEP removal behavior** - If KEEP is removed, email becomes eligible for deletion on next run.
6. **KEEP_* retention** - Absolute from email date (KEEP_7D = 7 days total, not 30+7)
7. **Thread age calculation** - Uses LATEST message date (handles threads with recent replies)
8. **Contact emails** - Fetches ALL email addresses for each contact in keeper groups

## Architecture Notes

### Current Flow (with Cache and Dynamic KEEP_* Labels)
```
startup:
    count_threads_with_label(KEEP) → log "500+ threads protected"
    _discover_keep_days_labels() → {"KEEP_7D": 7, "KEEP_6M": 180}
    _validate_cache() → check hashes → invalidate stale entries → prune old

search_threads(keep_days_labels) → builds compound OR query → yields thread_id
    ↓
is_cached_keep(thread_id)?
    ├─ YES → skip (stats.threads_skipped_cached++)
    └─ NO → fetch & evaluate
        ↓
    get_thread_info(thread_id) → ThreadInfo (uses latest message date)
        ↓
    validate age against min_threshold (label-specific or global)
        ↓
    _determine_status(thread_info) → decision
        ↓
    _save_to_cache(thread_info, status) [if keep decision]
        ↓
    _delete_thread() or update stats

cleanup:
    _finalize_cache() → update hashes & timestamp
```

### Compound Query Example
```
(older_than:30d -label:KEEP -label:KEEP_1W -label:KEEP_6M -in:trash -in:spam)
OR (older_than:7d label:KEEP_1W -in:trash -in:spam)
OR (older_than:180d label:KEEP_6M -in:trash -in:spam)
```

## Configuration

Current config (`config/config.yaml`):
```yaml
gmail:
  days_threshold: 30
  keep_label: "KEEP"
  batch_size: 100
  max_threads_per_run: 5000

keeper_groups:
  - "keeper"

behavior:
  dry_run: false
  permanent_delete: false

logging:
  level: "INFO"
  format: "text"
  file: "logs/cleanup.log"
```

## Resume Instructions

To continue this work:
1. Read this file for context
2. Read `docs/thread-caching-design.md` for full design
3. Check git status for uncommitted changes
4. Review "Next Steps" above
5. Run tests: `.venv/bin/python -m pytest tests/ -v`
