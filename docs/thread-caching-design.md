# Thread Loading Optimization & Caching Design

## Problem Statement

Current implementation fetches **every** thread matching the basic search criteria, then evaluates each one individually. This is inefficient because:

1. Threads preserved in previous runs are re-fetched and re-evaluated
2. Threads with certain labels could be excluded at search time
3. No incremental processing - each run starts from scratch

## Current Search Query

```
older_than:{days_threshold}d -label:{keep_label} -in:trash -in:spam
```

**Exclusions already in place:**
- `keep` label (configurable)
- Trash folder
- Spam folder

---

## Part 1: Pre-Exclude Search Optimizations

### 1.1 KEEP_nnn Labels (Retention-Based)

**Current behavior:** Threads with `KEEP_60`, `KEEP_90`, etc. are fetched, then evaluated based on email age vs retention period.

**Challenge:** We cannot blindly exclude `KEEP_nnn` labels because:
- A thread with `KEEP_60` that is 45 days old → KEEP (within retention)
- A thread with `KEEP_60` that is 75 days old → DELETE (retention expired)

**Optimization Strategy - Multi-tier queries:**

Instead of one query, run multiple queries with progressively longer date ranges:

```python
# Example with KEEP_30, KEEP_60, KEEP_90, KEEP_365 labels existing

# Query 1: Very old threads (> 365 days) - exclude all KEEP_* labels
older_than:365d -label:KEEP -label:KEEP_30 -label:KEEP_60 -label:KEEP_90 -label:KEEP_365 -in:trash -in:spam

# Query 2: Old threads (90-365 days) - threads with KEEP_365 are safe, others need checking
older_than:90d -older_than:365d -label:KEEP -label:KEEP_365 -in:trash -in:spam

# Query 3: Medium threads (60-90 days)
older_than:60d -older_than:90d -label:KEEP -label:KEEP_90 -label:KEEP_365 -in:trash -in:spam

# Query 4: Recent old threads (30-60 days)
older_than:30d -older_than:60d -label:KEEP -label:KEEP_60 -label:KEEP_90 -label:KEEP_365 -in:trash -in:spam
```

**Complexity vs Benefit Analysis:**
- Adds complexity to query construction
- Benefit depends on how many threads have KEEP_nnn labels
- **Recommendation:** Implement as optional optimization, default OFF

### 1.2 Starred Messages

**Gmail Query:** `-is:starred`

**Use Case:** Users often star important emails they want to keep.

**Configuration:**
```python
exclude_starred: bool = True  # Default: exclude starred
```

**Search modification:**
```
older_than:{days}d -label:{keep_label} -in:trash -in:spam -is:starred
```

### 1.3 Important Messages

**Gmail Query:** `-is:important`

**Use Case:** Gmail's importance markers (automatically applied).

**Configuration:**
```python
exclude_important: bool = False  # Default: don't exclude (too many false positives)
```

**Search modification:**
```
older_than:{days}d -label:{keep_label} -in:trash -in:spam -is:important
```

### 1.4 Category-Based Exclusions

Gmail categories can be used for selective cleanup:

| Category | Query | Description |
|----------|-------|-------------|
| Primary | `category:primary` | Main inbox |
| Social | `category:social` | Social network notifications |
| Promotions | `category:promotions` | Marketing, promotional |
| Updates | `category:updates` | Bills, receipts, statements |
| Forums | `category:forums` | Mailing lists, forums |

**Two approaches:**

**A. Exclude categories (keep them):**
```python
exclude_categories: List[str] = ["primary", "updates"]  # Keep primary inbox and bills
```
Query: `... -category:primary -category:updates`

**B. Include only categories (target them):**
```python
include_only_categories: List[str] = ["promotions", "social"]  # Only clean these
```
Query: `... (category:promotions OR category:social)`

**Configuration:**
```python
class CategoryFilter(BaseModel):
    mode: Literal["exclude", "include_only", "none"] = "none"
    categories: List[str] = []
```

### 1.5 Folder/Label Targeting

**Use Case:** Only clean certain folders, or exclude certain folders.

**Configuration:**
```python
exclude_labels: List[str] = []  # Labels to never touch
include_only_labels: List[str] = []  # If set, only process these labels
```

**Examples:**
```python
# Never touch work emails
exclude_labels = ["Work", "Projects", "Clients"]

# Only clean newsletters and notifications
include_only_labels = ["Newsletters", "Notifications", "Receipts"]
```

**Query modification:**
```
# Exclude mode
... -label:Work -label:Projects -label:Clients

# Include only mode
... (label:Newsletters OR label:Notifications OR label:Receipts)
```

### 1.6 Size-Based Filtering

**Use Case:** Keep large emails (often have attachments worth keeping).

**Gmail Query:** `smaller:{size}` or `larger:{size}`

**Configuration:**
```python
exclude_larger_than: Optional[str] = None  # e.g., "10M" - keep emails > 10MB
```

**Query modification:**
```
... smaller:10M  # Only process emails smaller than 10MB
```

### 1.7 Attachment Filtering

**Gmail Query:** `has:attachment`

**Configuration:**
```python
exclude_with_attachments: bool = False  # Keep emails with attachments
```

**Query modification:**
```
... -has:attachment
```

### 1.8 Processed Marker Label

**Use Case:** Mark threads we've decided to keep (by contact) so we don't re-evaluate them.

**Approach:**
1. After deciding to keep a thread (by contact), apply label `_KEEPER_PROCESSED`
2. Exclude this label in future searches
3. When keeper contacts change, remove labels and re-evaluate

**Query modification:**
```
... -label:_KEEPER_PROCESSED
```

**Pros:**
- Leverages Gmail's search (fast)
- Persistent across runs without local cache

**Cons:**
- Modifies user's mailbox (adds labels)
- Requires cleanup when keeper contacts change
- Uses Gmail API quota to apply labels

**Recommendation:** Offer as alternative to local cache, not both.

---

## Part 2: Complete Pre-Exclude Configuration Schema

```python
class SearchFilters(BaseModel):
    """Configuration for search-time exclusions."""

    # Basic exclusions (existing)
    keep_label: str = "KEEP"
    exclude_trash: bool = True
    exclude_spam: bool = True

    # Starred/Important
    exclude_starred: bool = True
    exclude_important: bool = False

    # Category filtering
    category_mode: Literal["none", "exclude", "include_only"] = "none"
    categories: List[str] = []

    # Label filtering
    exclude_labels: List[str] = []
    include_only_labels: List[str] = []

    # Size filtering
    max_size: Optional[str] = None  # e.g., "5M" - only process smaller

    # Attachment filtering
    exclude_with_attachments: bool = False

    # Processed marker (alternative to local cache)
    use_processed_label: bool = False
    processed_label_name: str = "_KEEPER_PROCESSED"

def build_search_query(
    days_threshold: int,
    filters: SearchFilters,
    keep_labels: List[str]  # All KEEP_* labels from Gmail
) -> str:
    """Build the Gmail search query with all exclusions."""

    parts = [f"older_than:{days_threshold}d"]

    # Core exclusions
    parts.append(f"-label:{filters.keep_label}")
    if filters.exclude_trash:
        parts.append("-in:trash")
    if filters.exclude_spam:
        parts.append("-in:spam")

    # Starred/Important
    if filters.exclude_starred:
        parts.append("-is:starred")
    if filters.exclude_important:
        parts.append("-is:important")

    # Category filtering
    if filters.category_mode == "exclude":
        for cat in filters.categories:
            parts.append(f"-category:{cat}")
    elif filters.category_mode == "include_only" and filters.categories:
        cat_query = " OR ".join(f"category:{c}" for c in filters.categories)
        parts.append(f"({cat_query})")

    # Label filtering
    for label in filters.exclude_labels:
        parts.append(f"-label:{label}")

    if filters.include_only_labels:
        label_query = " OR ".join(f"label:{l}" for l in filters.include_only_labels)
        parts.append(f"({label_query})")

    # Size filtering
    if filters.max_size:
        parts.append(f"smaller:{filters.max_size}")

    # Attachment filtering
    if filters.exclude_with_attachments:
        parts.append("-has:attachment")

    # Processed marker
    if filters.use_processed_label:
        parts.append(f"-label:{filters.processed_label_name}")

    return " ".join(parts)
```

---

## Part 3: Thread Decision Cache Design

### 3.1 Purpose

Cache decisions to avoid re-processing threads that:
- Were already preserved in previous runs
- Haven't changed since last evaluation

### 3.2 Cache Schema (SQLite)

```sql
-- Cache metadata
CREATE TABLE cache_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Stored values:
-- 'version' = '1'
-- 'keeper_emails_hash' = hash of sorted keeper email list
-- 'keep_labels_hash' = hash of KEEP_* labels
-- 'last_history_id' = Gmail history ID for incremental processing
-- 'last_run_at' = ISO timestamp

-- Thread decisions
CREATE TABLE thread_decisions (
    thread_id TEXT PRIMARY KEY,
    decision TEXT NOT NULL,  -- 'keep' or 'deleted'
    reason TEXT NOT NULL,    -- 'label', 'label_days', 'contact'
    detail TEXT,             -- label name or contact email
    thread_date TIMESTAMP,   -- for KEEP_nnn retention checking
    retention_days INTEGER,  -- if reason='label_days', the KEEP_nnn value
    checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    -- Indexes for efficient queries
    INDEX idx_decision (decision),
    INDEX idx_reason (reason),
    INDEX idx_checked_at (checked_at)
);

-- Deleted threads (for audit/undo)
CREATE TABLE deleted_threads (
    thread_id TEXT PRIMARY KEY,
    subject TEXT,
    deleted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    permanent BOOLEAN DEFAULT FALSE
);
```

### 3.3 Python Models

```python
from enum import Enum
from datetime import datetime
from typing import Optional
from pydantic import BaseModel

class CachedDecision(str, Enum):
    KEEP = "keep"
    DELETED = "deleted"

class CachedReason(str, Enum):
    LABEL = "label"           # KEEP label
    LABEL_DAYS = "label_days" # KEEP_nnn label
    CONTACT = "contact"       # Keeper contact match

class ThreadDecision(BaseModel):
    """Cached decision for a thread."""
    thread_id: str
    decision: CachedDecision
    reason: CachedReason
    detail: Optional[str] = None  # label name or contact email
    thread_date: datetime
    retention_days: Optional[int] = None  # for KEEP_nnn
    checked_at: datetime

class CacheMetadata(BaseModel):
    """Cache state metadata."""
    version: int = 1
    keeper_emails_hash: str
    keep_labels_hash: str
    last_history_id: Optional[str] = None
    last_run_at: Optional[datetime] = None
```

---

## Part 4: Cache Invalidation Rules

### 4.1 Full Cache Invalidation

**Triggers:**
- Cache version mismatch (schema change)
- User requests full re-scan (`--force-rescan` flag)

**Action:** Delete all decisions, start fresh.

### 4.2 Keeper Contact Changes

**Detection:** Compare `keeper_emails_hash` with current hash.

**If changed:**
- Invalidate decisions where `reason = 'contact'`
- Re-evaluate those threads on next run
- Update `keeper_emails_hash`

```python
def invalidate_contact_decisions(cache: ThreadCache) -> int:
    """Invalidate all contact-based decisions."""
    return cache.delete_decisions_by_reason(CachedReason.CONTACT)
```

### 4.3 KEEP_* Label Changes

**Detection:** Compare `keep_labels_hash` with current hash.

**If changed:**
- Invalidate decisions where `reason = 'label_days'`
- Re-evaluate those threads
- Update `keep_labels_hash`

### 4.4 Retention Expiration (KEEP_nnn)

**Detection:** For cached decisions with `reason = 'label_days'`:
- Calculate: `current_date - thread_date > retention_days`
- If true, retention has expired

**Action:**
- Remove from cache (will be re-evaluated)
- Or mark for re-evaluation

```python
def find_expired_retentions(cache: ThreadCache) -> List[str]:
    """Find threads where KEEP_nnn retention has expired."""
    now = datetime.now()
    expired = []

    for decision in cache.get_decisions_by_reason(CachedReason.LABEL_DAYS):
        if decision.retention_days:
            age_days = (now - decision.thread_date).days
            if age_days > decision.retention_days:
                expired.append(decision.thread_id)

    return expired
```

### 4.5 Thread-Level Invalidation (Gmail History API)

**Detection:** Use Gmail's History API to detect thread changes.

**Process:**
1. Store `lastHistoryId` after each run
2. On next run, query changes since `lastHistoryId`
3. Invalidate decisions for changed threads

```python
def get_changed_thread_ids(
    gmail_client: GmailClient,
    since_history_id: str
) -> Set[str]:
    """Get thread IDs that changed since history ID."""
    history = gmail_client.get_history(
        start_history_id=since_history_id,
        history_types=["messageAdded", "messageDeleted", "labelAdded", "labelRemoved"]
    )

    thread_ids = set()
    for record in history:
        for msg in record.get("messagesAdded", []):
            thread_ids.add(msg["message"]["threadId"])
        for msg in record.get("messagesDeleted", []):
            thread_ids.add(msg["message"]["threadId"])
        # ... etc

    return thread_ids
```

---

## Part 5: Optimized Processing Flow

```
┌─────────────────────────────────────────────────────────────────┐
│                     STARTUP PHASE                                │
├─────────────────────────────────────────────────────────────────┤
│  1. Load cache metadata                                          │
│  2. Load keeper emails → compute hash                            │
│  3. Load KEEP_* labels → compute hash                            │
│  4. Compare hashes with cached values                            │
│     ├─ Keeper changed? → Invalidate contact decisions            │
│     └─ Labels changed? → Invalidate label_days decisions         │
│  5. Check expired retentions → Mark for re-evaluation            │
│  6. (Optional) Query Gmail History → Invalidate changed threads  │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│                     SEARCH PHASE                                 │
├─────────────────────────────────────────────────────────────────┤
│  1. Build optimized search query (with all exclusions)           │
│  2. Execute search → Get thread IDs                              │
│  3. Filter out threads with cached "keep" decisions              │
│     (unless invalidated)                                         │
│  4. Result: List of threads to evaluate                          │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│                     EVALUATION PHASE                             │
├─────────────────────────────────────────────────────────────────┤
│  For each thread NOT in valid cache:                             │
│  1. Fetch thread details (get_thread_info)                       │
│  2. Evaluate preservation rules:                                 │
│     ├─ KEEP label? → Cache as (keep, label, label_name)          │
│     ├─ Keeper contact? → Cache as (keep, contact, email)         │
│     ├─ KEEP_nnn valid? → Cache as (keep, label_days, label, days)│
│     └─ None? → Delete thread                                     │
│  3. Update cache with decision                                   │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│                     CLEANUP PHASE                                │
├─────────────────────────────────────────────────────────────────┤
│  1. Update cache metadata (hashes, history_id, timestamp)        │
│  2. Prune stale cache entries (deleted threads, very old)        │
│  3. Log statistics                                               │
└─────────────────────────────────────────────────────────────────┘
```

---

## Part 6: Configuration Updates

### 6.1 New Settings Fields

```python
class Settings(BaseSettings):
    # ... existing fields ...

    # Search Filters
    exclude_starred: bool = Field(True, description="Exclude starred emails")
    exclude_important: bool = Field(False, description="Exclude important emails")
    exclude_with_attachments: bool = Field(False, description="Exclude emails with attachments")
    max_email_size: Optional[str] = Field(None, description="Max size to process, e.g., '5M'")

    category_mode: Literal["none", "exclude", "include_only"] = Field("none")
    categories: List[str] = Field(default_factory=list)

    exclude_labels: List[str] = Field(default_factory=list)
    include_only_labels: List[str] = Field(default_factory=list)

    # Caching
    enable_cache: bool = Field(True, description="Enable thread decision caching")
    cache_path: Optional[str] = Field(None, description="Path to cache DB")
    use_history_api: bool = Field(False, description="Use Gmail History API for incremental")

    # Alternative: Gmail-based processed marker
    use_processed_label: bool = Field(False, description="Use Gmail label instead of local cache")
    processed_label_name: str = Field("_KEEPER_PROCESSED")
```

### 6.2 Example Configuration

```yaml
gmail:
  days_threshold: 30
  keep_label: "KEEP"

  # Search exclusions
  exclude_starred: true
  exclude_important: false
  exclude_with_attachments: false
  max_email_size: null  # or "10M"

  # Category filtering
  category_mode: "exclude"  # Keep primary and updates
  categories:
    - "primary"
    - "updates"

  # Label filtering
  exclude_labels:
    - "Work"
    - "Important-Projects"
  include_only_labels: []  # Empty = all labels

# Caching
cache:
  enabled: true
  path: "/var/lib/gmail-cleanup/cache.db"
  use_history_api: false  # Advanced feature
```

---

## Part 7: Example Query Generation

### Scenario 1: Conservative Cleanup
```yaml
exclude_starred: true
category_mode: "include_only"
categories: ["promotions", "social"]
```

**Generated Query:**
```
older_than:30d -label:KEEP -in:trash -in:spam -is:starred (category:promotions OR category:social)
```

### Scenario 2: Aggressive Cleanup with Size Limit
```yaml
exclude_starred: false
exclude_important: false
exclude_with_attachments: true
max_email_size: "1M"
```

**Generated Query:**
```
older_than:30d -label:KEEP -in:trash -in:spam -has:attachment smaller:1M
```

### Scenario 3: Work-Safe Cleanup
```yaml
exclude_labels: ["Work", "Clients", "Projects"]
exclude_starred: true
exclude_important: true
```

**Generated Query:**
```
older_than:30d -label:KEEP -in:trash -in:spam -is:starred -is:important -label:Work -label:Clients -label:Projects
```

---

## Part 8: Performance Estimates

| Optimization | Impact | Complexity |
|-------------|--------|------------|
| Exclude starred | 5-20% fewer threads | Low |
| Category filtering | 30-70% fewer threads | Low |
| Size filtering | 10-30% fewer threads | Low |
| Attachment filtering | 20-40% fewer threads | Low |
| Label exclusions | Variable | Low |
| Decision cache | 80-95% fewer API calls on repeat runs | Medium |
| History API incremental | 95%+ fewer API calls | High |

---

## Implementation Priority

1. **Phase 1 (High Value, Low Effort):**
   - Add `exclude_starred` option
   - Add `category_mode` and category filtering
   - Add `exclude_labels` / `include_only_labels`

2. **Phase 2 (High Value, Medium Effort):**
   - Implement SQLite decision cache
   - Add cache invalidation logic

3. **Phase 3 (Medium Value, High Effort):**
   - Gmail History API integration
   - Multi-tier KEEP_nnn queries
   - Processed marker label option
