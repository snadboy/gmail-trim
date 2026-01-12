# Gmail Auto-Cleanup Project Status

**Last Updated:** 2026-01-12

## Current State

### Completed
- Initial implementation of core cleanup service
- Gmail client with label caching and retry logic
- Contacts client for keeper email groups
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
  - 96 tests passing

### In Progress
- None

## KEEP Label Patterns

### Accepted Formats
| Format | Example | Days | Description |
|--------|---------|------|-------------|
| `KEEP` | `KEEP` | Forever | Main keep label (excluded from search) |
| `KEEP_nD` | `KEEP_7D` | 7 | Days |
| `KEEP_nW` | `KEEP_2W` | 14 | Weeks (×7) |
| `KEEP_nM` | `KEEP_3M` | 90 | Months (×30) |

### Rejected Formats (logs warning)
- `KEEP60`, `KEEP7` - missing underscore
- `KEEP_30` - missing time unit suffix
- `KEEP_2Y` - year suffix not supported

## Commits (Latest Session)

```
49599c3 Stricter KEEP label pattern and show protected thread count
2f86546 Fix case-insensitive group lookup and KEEP label parsing
ee36e00 Add search filters and thread decision caching
24e44fe Initial implementation of gmail-auto-cleanup
```

## Next Steps

1. [x] Review and approve filter rationale
2. [x] Decide which Phase 1 filters to implement (all, defaults OFF)
3. [x] Update `Settings` class with new filter options
4. [x] Implement `build_search_query()` function with exclusions
5. [x] Add tests for query building
6. [x] Implement Phase 2 SQLite cache
7. [x] Add cache invalidation logic
8. [x] Test end-to-end with real Gmail account (dry run successful)
9. [ ] Run actual cleanup (remove --dry-run)
10. [ ] (Future) Phase 3: Gmail History API for incremental processing

## Key Decisions Made

1. **Default filter settings** - ALL filters OFF by default. User must explicitly enable.
2. **Category filtering** - NOT implementing. Labels and keeper contact groups are the prime directive.
3. **Cache storage location** - Config directory (alongside token.json)
4. **KEEP label format** - Strict format: KEEP_nD/W/M only. Old formats rejected with warning.
5. **KEEP removal behavior** - If KEEP is removed, email becomes eligible for deletion on next run.

## Architecture Notes

### Current Flow (with Cache)
```
startup:
    count_threads_with_label(KEEP) → log "500+ threads protected"
    _validate_cache() → check hashes → invalidate stale entries → prune old

search_threads() → yields thread_id
    ↓
is_cached_keep(thread_id)?
    ├─ YES → skip (stats.threads_skipped_cached++)
    └─ NO → fetch & evaluate
        ↓
    get_thread_info(thread_id) → ThreadInfo
        ↓
    _determine_status(thread_info) → decision
        ↓
    _save_to_cache(thread_info, status) [if keep decision]
        ↓
    _delete_thread() or update stats

cleanup:
    _finalize_cache() → update hashes & timestamp
```

## Resume Instructions

To continue this work:
1. Read this file for context
2. Read `docs/thread-caching-design.md` for full design
3. Check git status for uncommitted changes
4. Review "Next Steps" above
