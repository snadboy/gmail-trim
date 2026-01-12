# Gmail Auto-Cleanup Project Status

**Last Updated:** 2026-01-12

## Current State

### Completed
- Initial implementation of core cleanup service
- Gmail client with label caching and retry logic
- Contacts client for keeper email groups
- Thread processing with KEEP and KEEP_nnn label support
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
  - Full test coverage (23 new tests, 83 total passing)

### In Progress
- None

## Active Design: Thread Caching & Pre-Exclude Filters

### Problem
Current implementation fetches every thread matching basic criteria, then evaluates each one. Inefficient for:
1. Re-processing threads already kept in previous runs
2. Missing easy search-time exclusions

### Proposed Solution

#### Phase 1: Pre-Exclude Search Filters
Add configurable search-time exclusions:

| Filter | Query Addition | Rationale | Default |
|--------|---------------|-----------|---------|
| Starred | `-is:starred` | User's explicit "important" marker | ON |
| Important | `-is:important` | Gmail's auto-importance | OFF |
| Categories | `category:X` / `-category:X` | Target low-value categories (promotions, social) | OFF |
| Size | `smaller:{size}` | Large emails often have valuable attachments | OFF |
| Attachments | `-has:attachment` | Attachments = effort = value | OFF |
| Labels | `-label:X` | Exclude specific folders/labels | OFF |

#### Phase 2: Decision Cache (SQLite)
- Cache thread decisions (keep/delete with reason)
- Skip re-evaluation of cached "keep" decisions
- Invalidate on: keeper contacts change, KEEP_* labels change, retention expiration

#### Phase 3: Gmail History API (Future)
- Incremental processing using Gmail's change tracking
- Only re-evaluate threads that changed since last run

### Design Document
Full design in: `docs/thread-caching-design.md`

## Files Modified (Uncommitted)

```
M src/gmail_cleanup/cleanup_service.py
M src/gmail_cleanup/gmail_client.py
M src/gmail_cleanup/main.py
M src/gmail_cleanup/models.py
M tests/conftest.py
M tests/test_cleanup_service.py
M tests/test_models.py
```

## Next Steps

1. [x] Review and approve filter rationale
2. [x] Decide which Phase 1 filters to implement (all, defaults OFF)
3. [x] Update `Settings` class with new filter options
4. [x] Implement `build_search_query()` function with exclusions
5. [x] Add tests for query building
6. [x] Implement Phase 2 SQLite cache
7. [x] Add cache invalidation logic
8. [ ] Test end-to-end with real Gmail account
9. [ ] (Future) Phase 3: Gmail History API for incremental processing

## Key Decisions Made (2026-01-12)

1. **Default filter settings** - ALL filters OFF by default. User must explicitly enable.
2. **Category filtering** - NOT implementing. Labels and keeper contact groups are the prime directive.
3. **Cache storage location** - Config directory (alongside token.json)
4. **Implementation order** - Phase 1 first (search filters), then Phase 2 (caching)

## Architecture Notes

### Current Flow (with Cache - IMPLEMENTED)
```
startup:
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
