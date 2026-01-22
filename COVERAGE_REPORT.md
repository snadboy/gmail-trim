# Test Coverage Report - Gmail Auto-Cleanup

**Generated:** 2026-01-21
**Test Suite:** 101 tests passing ✅
**Overall Coverage:** 58.8%

---

## Executive Summary

The codebase has **good coverage of core business logic** (models, cache, contacts) but **needs tests for infrastructure code** (CLI, auth, API utils).

### Coverage Breakdown

| Category | Coverage | Status |
|----------|----------|--------|
| **Core Logic** (models, cache, contacts) | **91%** | ✅ Excellent |
| **API Clients** (gmail, contacts, api_utils) | **67%** | ⚠️  Good, needs edge cases |
| **Service Layer** (cleanup_service) | **57%** | ⚠️  Needs error path tests |
| **Infrastructure** (main, auth, logging, config) | **23%** | ❌ Needs attention |

---

## Detailed Coverage by Module

### ✅ Excellent Coverage (>90%)

| Module | Coverage | Lines | Missing | Notes |
|--------|----------|-------|---------|-------|
| `__init__.py` | 100.0% | 1 | 0 | Perfect |
| `models.py` | 94.5% | 125 | 4 | Excellent - only edge cases missing |
| `contacts_client.py` | 91.0% | 74 | 6 | Great coverage of API interactions |

**What's Tested:**
- ✅ All Pydantic models and validators
- ✅ Email address parsing and normalization
- ✅ Thread status tracking
- ✅ KEEP label pattern matching (KEEP_nD/W/M)
- ✅ Contact group lookups (case-insensitive)
- ✅ Batch email fetching from People API

**Missing (Low Priority):**
- Edge case: Empty email addresses in models
- Edge case: Invalid location lookups

---

### ⚠️ Good Coverage (70-90%)

| Module | Coverage | Lines | Missing | Notes |
|--------|----------|-------|---------|-------|
| `cache.py` | 87.3% | 183 | 17 | Good SQLite operations coverage |
| `exceptions.py` | 85.2% | 27 | 4 | Most exceptions tested |

**What's Tested:**
- ✅ SQLite schema creation and migrations
- ✅ Decision caching (save, get, delete)
- ✅ Cache invalidation (by reason, expired retentions)
- ✅ Metadata operations (hashes, timestamps)
- ✅ Cache statistics

**Missing (Medium Priority):**
- Cache pruning with different age thresholds
- Context manager error handling
- Version mismatch scenarios

---

### ⚠️ Moderate Coverage (50-70%)

| Module | Coverage | Lines | Missing | Notes |
|--------|----------|-------|---------|-------|
| `gmail_client.py` | 67.1% | 198 | 66 | API client needs edge case tests |
| `config.py` | 65.9% | 154 | 34 | YAML flattening needs tests |
| `cleanup_service.py` | 57.1% | 260 | 105 | Service orchestration needs error tests |

**What's Tested:**
- ✅ Gmail search query building (15 test cases!)
- ✅ Label caching and lookup
- ✅ Email extraction from headers
- ✅ Basic thread processing flow
- ✅ Config loading from environment
- ✅ Settings validation

**Missing (High Priority):**

**cleanup_service.py:**
- Signal handling and graceful shutdown
- Cache validation and finalization
- Hash computation for keeper emails/labels
- Webhook sending
- Thread age validation edge cases
- KEEP_* label expiration logic

**gmail_client.py:**
- Thread info extraction (get_thread_info)
- Trash/delete operations error handling
- Email extraction fallback to regex
- Label name resolution

**config.py:**
- YAML config flattening for nested structures
- Custom settings source integration
- Global variable edge cases

---

### ❌ Low Coverage (<50%)

| Module | Coverage | Lines | Missing | Notes |
|--------|----------|-------|---------|-------|
| `logging_config.py` | 48.4% | 52 | 23 | Formatter configs untested |
| `api_utils.py` | **42.2%** | 35 | 17 | **NEW module - needs tests!** |
| `auth.py` | 0.0% | 65 | 65 | OAuth flow needs mocking |
| `main.py` | 0.0% | 170 | 170 | CLI needs integration tests |

**What's NOT Tested:**

**api_utils.py (NEW - HIGH PRIORITY):**
- ❌ Retry logic with exponential backoff
- ❌ Rate limit handling (429 errors)
- ❌ Transient error retry (5xx)
- ❌ Max retries exhaustion
- ❌ Retry-After header parsing

**auth.py:**
- ❌ OAuth consent flow
- ❌ Token refresh
- ❌ Credential loading
- ❌ Token saving with permissions
- ❌ Windows vs Unix permission handling

**main.py:**
- ❌ All CLI commands (run, auth, config, labels, groups)
- ❌ Command-line argument parsing
- ❌ Exit codes
- ❌ Error handling and user messages
- ❌ Rich table output

**logging_config.py:**
- ❌ JSON vs text formatter configuration
- ❌ File handler setup
- ❌ Log rotation
- ❌ Logger factory integration

---

## Test Gaps Analysis

### 🔴 Critical Gaps (Fix Immediately)

1. **api_utils.py - NEW MODULE (42% coverage)**
   - **Why Critical:** Shared retry logic affects all API calls
   - **Risk:** Failures could break both Gmail and Contacts clients
   - **What to Test:**
     - Exponential backoff timing
     - Rate limit (429) handling
     - Retry-After header parsing
     - Max retries behavior
     - Non-retryable errors (400, 404, etc.)

2. **cleanup_service.py error paths (57% coverage)**
   - **Why Critical:** Main orchestration logic
   - **Risk:** Unhandled exceptions could corrupt cache or lose data
   - **What to Test:**
     - Signal handling (SIGTERM, SIGINT)
     - Max runtime exceeded
     - API errors during thread processing
     - Webhook failures (should not block)
     - Cache invalidation scenarios

3. **gmail_client.py thread extraction (67% coverage)**
   - **Why Critical:** Core data extraction logic
   - **Risk:** Malformed emails could crash cleanup
   - **What to Test:**
     - Threads with no messages
     - Missing headers (subject, date, from)
     - Invalid date formats
     - Empty address fields
     - Malformed email addresses

---

### 🟡 Medium Priority Gaps

4. **main.py CLI (0% coverage)**
   - **Why Medium:** CLI is tested manually but fragile
   - **Impact:** Breaking changes to CLI not caught
   - **What to Test:**
     - Command parsing (dry-run, days, config)
     - Help text generation
     - Error messages
     - Exit codes on success/failure

5. **auth.py OAuth flow (0% coverage)**
   - **Why Medium:** OAuth is complex but stable
   - **Impact:** Auth failures hard to debug
   - **What to Test:**
     - Token loading and refresh
     - Expired token handling
     - Missing credentials file
     - Windows permission handling

---

### 🟢 Low Priority Gaps

6. **logging_config.py (48% coverage)**
   - **Why Low:** Logging failures don't affect core logic
   - **What to Test:** Formatter configuration, file rotation

7. **config.py YAML flattening (66% coverage)**
   - **Why Low:** Config structure is stable
   - **What to Test:** Nested YAML edge cases

---

## Recommended Action Plan

### Phase 1: Critical Coverage (Week 1)

**Goal:** Fix critical gaps in new and core modules

1. **Add api_utils.py tests** (Est: 2-3 hours)
   ```python
   # tests/test_api_utils.py
   - test_retry_on_rate_limit_429
   - test_retry_on_server_error_500
   - test_max_retries_exhausted
   - test_non_retryable_error_400
   - test_retry_after_header
   - test_exponential_backoff_timing
   ```

2. **Add cleanup_service.py error path tests** (Est: 3-4 hours)
   ```python
   # tests/test_cleanup_service.py (expand existing)
   - test_signal_handling_sigterm
   - test_max_runtime_exceeded
   - test_thread_processing_error_recovery
   - test_webhook_failure_doesnt_block
   - test_cache_invalidation_on_keeper_change
   ```

3. **Add gmail_client.py edge case tests** (Est: 2 hours)
   ```python
   # tests/test_gmail_client.py (expand existing)
   - test_get_thread_info_no_messages
   - test_get_thread_info_missing_headers
   - test_get_thread_info_invalid_date
   - test_extract_emails_malformed
   ```

**Target Coverage After Phase 1:** 70-75%

---

### Phase 2: Integration Coverage (Week 2)

**Goal:** Add CLI and auth tests

4. **Add main.py CLI tests** (Est: 4-5 hours)
   ```python
   # tests/test_main.py
   - test_run_command_dry_run
   - test_run_command_with_days_override
   - test_auth_command
   - test_labels_command
   - test_groups_command
   - test_config_command
   - test_error_exit_codes
   ```

5. **Add auth.py tests with mocking** (Est: 3 hours)
   ```python
   # tests/test_auth.py
   - test_get_credentials_from_file
   - test_token_refresh
   - test_oauth_flow (mocked)
   - test_windows_permission_handling
   ```

**Target Coverage After Phase 2:** 80-85%

---

### Phase 3: Polish (Optional)

6. **Add logging and config edge cases** (Est: 2 hours)
   - logging_config.py formatter tests
   - config.py YAML edge cases

**Target Coverage After Phase 3:** 85-90%

---

## Coverage Goals

| Timeframe | Target | Current | Delta |
|-----------|--------|---------|-------|
| **Now** | - | 58.8% | - |
| **Phase 1** (1 week) | 70-75% | 58.8% | +12-17% |
| **Phase 2** (2 weeks) | 80-85% | 58.8% | +22-27% |
| **Phase 3** (3 weeks) | 85-90% | 58.8% | +27-32% |

---

## Why Not 100%?

Some code is difficult/impractical to test:

- **CLI main()** - Typer integration is tested via end-to-end
- **OAuth browser flow** - Requires browser interaction
- **Signal handlers** - Hard to test in pytest
- **File permission setting** - Platform-specific

**Industry Standard:** 80% coverage is considered excellent for production code.

---

## Testing Infrastructure Quality

### ✅ Strengths

- **101 tests passing** with no failures
- **Excellent fixtures** in conftest.py
- **Good mocking** of Google API calls
- **pytest-mock** integration for clean mocks
- **pytest-cov** for coverage tracking
- **Fast test suite** (~8 seconds)

### 💡 Recommendations

1. **Add pytest markers** for slow tests
   ```python
   @pytest.mark.integration
   @pytest.mark.slow
   ```

2. **Add test categories**
   ```bash
   pytest -m "not slow"  # Skip slow tests
   pytest -m "integration"  # Only integration tests
   ```

3. **Add coverage threshold** to CI
   ```toml
   [tool.coverage.report]
   fail_under = 70  # Fail if coverage drops below 70%
   ```

4. **Pre-commit hook** for coverage
   ```bash
   pytest --cov --cov-fail-under=70
   ```

---

## Conclusion

**Current State:** 58.8% coverage with excellent core logic coverage but gaps in infrastructure.

**Recommendation:** Focus on **Phase 1 (api_utils.py + error paths)** to reach 70%+ coverage in the critical paths. The CLI and auth tests can wait for Phase 2 since those are tested manually during development.

The test suite is well-structured and comprehensive for the core business logic. The gaps are primarily in infrastructure code (CLI, auth, logging) which is less critical but should be addressed for production deployment.
