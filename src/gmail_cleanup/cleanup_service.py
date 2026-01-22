"""Core cleanup service orchestrating the email cleanup process."""

import signal
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional, Set, Tuple

import requests

from gmail_cleanup.cache import (
    CachedDecision,
    CachedReason,
    ThreadCache,
    ThreadDecision,
    compute_hash,
)
from gmail_cleanup.config import Settings
from gmail_cleanup.contacts_client import ContactsClient
from gmail_cleanup.exceptions import GmailCleanupError
from gmail_cleanup.gmail_client import GmailClient
from gmail_cleanup.logging_config import get_logger
from gmail_cleanup.models import (
    AddressLocation,
    RunStatistics,
    ThreadInfo,
    ThreadStatus,
    WebhookPayload,
    is_unrecognized_keep_label,
    parse_keep_days_label,
)

logger = get_logger("cleanup_service")


class CleanupService:
    """Orchestrates the Gmail cleanup process."""

    def __init__(
        self,
        gmail_client: GmailClient,
        contacts_client: ContactsClient,
        settings: Settings,
    ):
        """Initialize the cleanup service.

        Args:
            gmail_client: Gmail API client
            contacts_client: Contacts API client
            settings: Application settings
        """
        self.gmail = gmail_client
        self.contacts = contacts_client
        self.settings = settings
        self._keeper_emails: Optional[Set[str]] = None
        self._keep_days_labels: Optional[dict] = None  # {label_name: retention_days}
        self._shutdown_requested = False
        self._start_time: Optional[float] = None
        self._cache: Optional[ThreadCache] = None

        # Initialize cache if enabled
        if settings.enable_cache:
            cache_path = settings.cache_path
            if cache_path is None:
                # Default: alongside token.json
                cache_path = settings.token_path.parent / "thread_cache.db"
            self._cache = ThreadCache(cache_path)
            logger.debug("Cache initialized", path=str(cache_path))

    def run(self) -> RunStatistics:
        """Execute the cleanup process.

        Returns:
            Statistics about the cleanup run
        """
        stats = RunStatistics(
            started_at=datetime.now(),
            dry_run=self.settings.dry_run,
            cache_enabled=self._cache is not None,
        )
        self._start_time = time.time()

        # Set up signal handlers for graceful shutdown
        self._setup_signal_handlers()

        try:
            logger.info(
                "Starting cleanup run",
                dry_run=self.settings.dry_run,
                days_threshold=self.settings.days_threshold,
                keep_label=self.settings.keep_label,
                keeper_groups=self.settings.keeper_groups,
                exclude_starred=self.settings.exclude_starred,
                exclude_important=self.settings.exclude_important,
                exclude_with_attachments=self.settings.exclude_with_attachments,
                max_email_size=self.settings.max_email_size,
                exclude_labels=self.settings.exclude_labels or [],
                include_only_labels=self.settings.include_only_labels or [],
                cache_enabled=self._cache is not None,
            )

            # Verify keep label exists and count protected threads
            self.gmail.verify_label_exists(self.settings.keep_label)
            keep_count = self.gmail.count_threads_with_label(self.settings.keep_label)
            count_display = f"{keep_count}+" if keep_count >= 500 else str(keep_count)
            logger.info(
                "Threads protected by KEEP label (excluded from search)",
                label=self.settings.keep_label,
                thread_count=count_display,
            )

            # Load keeper emails
            self._load_keeper_emails()

            # Discover KEEP_* labels for dynamic retention
            self._discover_keep_days_labels()

            # Validate cache and handle invalidation
            self._validate_cache()

            # Process threads
            self._process_threads(stats)

            # Update cache metadata after successful run
            self._finalize_cache()

        except GmailCleanupError as e:
            logger.error("Cleanup failed", error=str(e))
            stats.threads_errored += 1
            self._send_webhook(stats, error=str(e))
            raise
        except Exception as e:
            logger.error("Unexpected error", error=str(e), exc_info=True)
            stats.threads_errored += 1
            self._send_webhook(stats, error=str(e))
            raise
        finally:
            stats.completed_at = datetime.now()

        # Log summary
        self._log_summary(stats)

        # Send webhook notification
        self._send_webhook(stats)

        return stats

    def _load_keeper_emails(self) -> None:
        """Load email addresses from keeper contact groups."""
        if not self.settings.keeper_groups:
            self._keeper_emails = set()
            logger.info("No keeper groups configured")
            return

        self._keeper_emails = self.contacts.get_keeper_emails(
            self.settings.keeper_groups
        )
        logger.info(
            "Loaded keeper emails",
            count=len(self._keeper_emails),
            sample=list(self._keeper_emails)[:3] if self._keeper_emails else [],
        )

    def _discover_keep_days_labels(self) -> None:
        """Discover KEEP_* labels and their retention periods.

        Scans all Gmail labels for KEEP_nD/W/M patterns and builds a mapping
        of label names to retention days. This enables the compound query to
        handle each KEEP_* label with its own age threshold.
        """
        all_labels = self.gmail.get_labels()
        self._keep_days_labels = {}

        for label_name in all_labels.keys():
            days = parse_keep_days_label(label_name)
            if days is not None:
                self._keep_days_labels[label_name] = days

        if self._keep_days_labels:
            logger.info(
                "Discovered KEEP_* labels for dynamic retention",
                labels=self._keep_days_labels,
            )
        else:
            logger.info("No KEEP_* labels discovered")

    def _get_keeper_emails_hash(self) -> str:
        """Compute hash of keeper emails.

        Returns:
            SHA256 hash (truncated to 16 chars) of keeper emails
        """
        return compute_hash(self._keeper_emails or set())

    def _get_keep_labels_hash(self) -> str:
        """Compute hash of KEEP_* label names.

        Returns:
            SHA256 hash (truncated to 16 chars) of KEEP_* label names
        """
        all_labels = self.gmail.get_labels()
        keep_labels = {
            name for name in all_labels.keys()
            if parse_keep_days_label(name) is not None
        }
        return compute_hash(keep_labels)

    def _validate_cache(self) -> None:
        """Validate cache and invalidate stale entries."""
        if not self._cache:
            return

        # Check keeper emails hash
        current_keeper_hash = self._get_keeper_emails_hash()
        stored_keeper_hash = self._cache.get_keeper_emails_hash()
        if stored_keeper_hash and stored_keeper_hash != current_keeper_hash:
            count = self._cache.invalidate_by_reason(CachedReason.CONTACT)
            logger.info(
                "Keeper contacts changed, invalidated contact-based decisions",
                invalidated=count,
            )

        # Check KEEP_* labels hash
        current_labels_hash = self._get_keep_labels_hash()
        stored_labels_hash = self._cache.get_keep_labels_hash()
        if stored_labels_hash and stored_labels_hash != current_labels_hash:
            count = self._cache.invalidate_by_reason(CachedReason.LABEL_DAYS)
            logger.info(
                "KEEP_* labels changed, invalidated label-days decisions",
                invalidated=count,
            )

        # Check for expired retentions
        expired_count = self._cache.invalidate_expired_retentions()
        if expired_count:
            logger.info("Invalidated expired retention decisions", count=expired_count)

        # Prune old entries
        pruned = self._cache.prune_old_entries(self.settings.cache_prune_days)
        if pruned:
            logger.debug("Pruned old cache entries", count=pruned)

        # Log cache stats
        cache_stats = self._cache.get_stats()
        logger.info(
            "Cache validated",
            total_entries=cache_stats.total_entries,
            keep_by_label=cache_stats.keep_by_label,
            keep_by_label_days=cache_stats.keep_by_label_days,
            keep_by_contact=cache_stats.keep_by_contact,
        )

    def _finalize_cache(self) -> None:
        """Update cache metadata after successful run."""
        if not self._cache:
            return

        # Store current hashes
        self._cache.set_keeper_emails_hash(self._get_keeper_emails_hash())
        self._cache.set_keep_labels_hash(self._get_keep_labels_hash())

        # Store run timestamp
        self._cache.set_last_run_at(datetime.now())

        logger.debug("Cache metadata updated")

    def _save_to_cache(
        self,
        thread_info: ThreadInfo,
        status: ThreadStatus,
    ) -> None:
        """Save a thread decision to cache.

        Args:
            thread_info: Thread information
            status: Determined status
        """
        if not self._cache:
            return

        # Only cache "keep" decisions (deleted threads are gone)
        if status not in (
            ThreadStatus.PRESERVED_BY_LABEL,
            ThreadStatus.PRESERVED_BY_LABEL_DAYS,
            ThreadStatus.PRESERVED_BY_CONTACT,
        ):
            return

        # Map status to cache reason
        reason_map = {
            ThreadStatus.PRESERVED_BY_LABEL: CachedReason.LABEL,
            ThreadStatus.PRESERVED_BY_LABEL_DAYS: CachedReason.LABEL_DAYS,
            ThreadStatus.PRESERVED_BY_CONTACT: CachedReason.CONTACT,
        }

        decision = ThreadDecision(
            thread_id=thread_info.id,
            decision=CachedDecision.KEEP,
            reason=reason_map[status],
            detail=thread_info.preserved_by_label or thread_info.preserved_by_contact,
            thread_date=thread_info.date,
            retention_days=thread_info.retention_days,
        )

        self._cache.save_decision(decision)

    def _validate_thread_age(self, thread_info: ThreadInfo) -> Tuple[bool, int, int]:
        """Validate if thread meets age threshold for processing.

        Args:
            thread_info: Thread information

        Returns:
            Tuple of (is_valid, age_days, min_threshold)
            - is_valid: True if thread meets age threshold
            - age_days: Actual age of thread in days
            - min_threshold: Minimum age threshold that applies
        """
        now = datetime.now(timezone.utc)
        thread_date = thread_info.date
        if thread_date.tzinfo is None:
            thread_date = thread_date.replace(tzinfo=timezone.utc)
        age_days = (now - thread_date).days

        # Determine minimum age threshold for this thread
        min_threshold = self.settings.days_threshold
        if self._keep_days_labels:
            # Check if thread has any KEEP_* labels
            for label_name in thread_info.label_names:
                if label_name in self._keep_days_labels:
                    label_days = self._keep_days_labels[label_name]
                    min_threshold = min(min_threshold, label_days)

        is_valid = age_days >= min_threshold
        return (is_valid, age_days, min_threshold)

    def _handle_thread_status(
        self, thread_info: ThreadInfo, status: ThreadStatus, stats: RunStatistics
    ) -> None:
        """Handle a thread based on its determined status.

        Args:
            thread_info: Thread information
            status: Determined status
            stats: Statistics to update
        """
        if status == ThreadStatus.PRESERVED_BY_LABEL:
            stats.threads_preserved_by_label += 1
            self._save_to_cache(thread_info, status)
            logger.debug(
                "Thread preserved by label",
                thread_id=thread_info.id,
                subject=thread_info.subject,
                label=thread_info.preserved_by_label,
            )
        elif status == ThreadStatus.PRESERVED_BY_LABEL_DAYS:
            stats.threads_preserved_by_label_days += 1
            self._save_to_cache(thread_info, status)
            logger.debug(
                "Thread preserved by KEEP_nnn label",
                thread_id=thread_info.id,
                subject=thread_info.subject,
                label=thread_info.preserved_by_label,
                retention_days=thread_info.retention_days,
            )
        elif status == ThreadStatus.PRESERVED_BY_CONTACT:
            stats.threads_preserved_by_contact += 1
            self._save_to_cache(thread_info, status)
            # Update contact location stats
            for loc in thread_info.preserved_contact_locations:
                stats.contact_location_stats.increment(loc)
            logger.debug(
                "Thread preserved by contact",
                thread_id=thread_info.id,
                subject=thread_info.subject,
                contact=thread_info.preserved_by_contact,
                locations=[loc.value for loc in thread_info.preserved_contact_locations],
            )
        else:
            # Delete the thread
            self._delete_thread(thread_info, stats)

    def _process_single_thread(
        self, thread_id: str, stats: RunStatistics
    ) -> bool:
        """Process a single thread.

        Args:
            thread_id: Thread ID to process
            stats: Statistics to update

        Returns:
            True if processing should continue, False if should stop
        """
        try:
            # Check cache first (skip if already known to be kept)
            if self._cache and self._cache.is_cached_keep(thread_id):
                stats.threads_skipped_cached += 1
                logger.debug("Thread skipped (cached keep)", thread_id=thread_id)
                return True

            thread_info = self.gmail.get_thread_info(thread_id)
            stats.threads_scanned += 1

            # Validate thread age
            is_valid_age, age_days, min_threshold = self._validate_thread_age(thread_info)
            if not is_valid_age:
                stats.threads_skipped_too_new += 1
                logger.warning(
                    "Thread skipped (not old enough)",
                    thread_id=thread_id,
                    age_days=age_days,
                    threshold=min_threshold,
                    date=thread_info.date.isoformat(),
                )
                return True

            # Determine if thread should be preserved
            status = self._determine_status(thread_info)
            thread_info.status = status

            # Handle thread based on status
            self._handle_thread_status(thread_info, status, stats)

            # Log progress periodically
            if stats.threads_scanned % 100 == 0:
                self._log_progress(stats)

            return True

        except Exception as e:
            logger.error(
                "Error processing thread",
                thread_id=thread_id,
                error=str(e),
            )
            stats.threads_errored += 1
            return True

    def _process_threads(self, stats: RunStatistics) -> None:
        """Process threads matching cleanup criteria.

        Args:
            stats: Statistics object to update
        """
        thread_ids = self.gmail.search_threads(
            days_threshold=self.settings.days_threshold,
            keep_label=self.settings.keep_label,
            batch_size=self.settings.batch_size,
            max_results=self.settings.max_threads,
            exclude_starred=self.settings.exclude_starred,
            exclude_important=self.settings.exclude_important,
            exclude_with_attachments=self.settings.exclude_with_attachments,
            max_email_size=self.settings.max_email_size,
            exclude_labels=self.settings.exclude_labels,
            include_only_labels=self.settings.include_only_labels,
            keep_days_labels=self._keep_days_labels,
        )

        for thread_id in thread_ids:
            # Check for shutdown
            if self._should_stop():
                logger.info("Shutdown requested, stopping gracefully")
                break

            # Process thread
            if not self._process_single_thread(thread_id, stats):
                break

    def _determine_status(self, thread_info: ThreadInfo) -> ThreadStatus:
        """Determine if a thread should be preserved.

        Precedence (highest to lowest):
        1. KEEP label - keep forever
        2. KEEPER contact - keep forever (tracks location)
        3. KEEP_nnn label - keep for nnn days (longest wins)

        Args:
            thread_info: Thread information

        Returns:
            ThreadStatus indicating preservation reason or pending deletion
        """
        # 1. Check for KEEP label (keep forever)
        keep_label_id = self.gmail.get_label_id(self.settings.keep_label)
        if keep_label_id and keep_label_id in thread_info.labels:
            thread_info.preserved_by_label = self.settings.keep_label
            thread_info.retention_days = None  # None means forever
            return ThreadStatus.PRESERVED_BY_LABEL

        # 2. Check if any address is in keeper contacts (keep forever)
        keeper_match = self._find_keeper_contact(thread_info)
        if keeper_match:
            contact_email, locations = keeper_match
            thread_info.preserved_by_contact = contact_email
            thread_info.preserved_contact_locations = locations
            thread_info.retention_days = None  # None means forever
            return ThreadStatus.PRESERVED_BY_CONTACT

        # 3. Check for KEEP_nnn labels (keep for nnn days)
        keep_days_result = self._check_keep_days_labels(thread_info)
        if keep_days_result:
            label_name, days = keep_days_result
            # Check if email is still within retention period
            now = datetime.now(timezone.utc)
            thread_date = thread_info.date
            if thread_date.tzinfo is None:
                thread_date = thread_date.replace(tzinfo=timezone.utc)
            email_age_days = (now - thread_date).days
            if email_age_days <= days:
                thread_info.preserved_by_label = label_name
                thread_info.retention_days = days
                return ThreadStatus.PRESERVED_BY_LABEL_DAYS

        return ThreadStatus.PENDING

    def _find_keeper_contact(
        self, thread_info: ThreadInfo
    ) -> Optional[Tuple[str, list]]:
        """Find if any address in the thread is in keeper contacts.

        Args:
            thread_info: Thread information

        Returns:
            Tuple of (matching email, list of AddressLocations) or None
        """
        if not self._keeper_emails:
            return None

        # Check all addresses and find which locations contain keeper emails
        for address in thread_info.addresses.all_addresses:
            if address in self._keeper_emails:
                locations = thread_info.addresses.find_address_locations(address)
                return (address, locations)

        return None

    def _check_keep_days_labels(
        self, thread_info: ThreadInfo
    ) -> Optional[Tuple[str, int]]:
        """Check for KEEP_nD/W/M labels and return the longest retention.

        Args:
            thread_info: Thread information

        Returns:
            Tuple of (label_name, days) for the longest retention, or None
        """
        max_days = 0
        max_label = None

        for label_name in thread_info.label_names:
            days = parse_keep_days_label(label_name)
            if days is not None and days > max_days:
                max_days = days
                max_label = label_name
            elif is_unrecognized_keep_label(label_name):
                logger.warning(
                    "Unrecognized KEEP label format",
                    label=label_name,
                    thread_id=thread_info.id,
                    hint="Use KEEP_nD, KEEP_nW, or KEEP_nM format",
                )

        if max_label:
            return (max_label, max_days)
        return None

    def _delete_thread(self, thread_info: ThreadInfo, stats: RunStatistics) -> None:
        """Delete or trash a thread.

        Args:
            thread_info: Thread to delete
            stats: Statistics to update
        """
        if self.settings.dry_run:
            from_addrs = list(thread_info.addresses.from_addresses)[:3]
            # Get human-readable labels (filter out internal ones)
            display_labels = [
                lbl for lbl in thread_info.label_names
                if not lbl.startswith("CATEGORY_")
            ][:5]
            logger.info(
                "Would delete thread (dry run)",
                thread_id=thread_info.id,
                subject=thread_info.subject,
                date=thread_info.date.isoformat(),
                message_count=thread_info.message_count,
                from_addresses=from_addrs,
                labels=display_labels,
            )
            stats.threads_deleted += 1
            return

        if self.settings.permanent_delete:
            success = self.gmail.delete_thread(thread_info.id)
        else:
            success = self.gmail.trash_thread(thread_info.id)

        if success:
            thread_info.status = ThreadStatus.DELETED
            stats.threads_deleted += 1
            logger.info(
                "Deleted thread",
                thread_id=thread_info.id,
                subject=thread_info.subject,
                permanent=self.settings.permanent_delete,
            )
        else:
            thread_info.status = ThreadStatus.ERROR
            stats.threads_errored += 1

    def _should_stop(self) -> bool:
        """Check if the service should stop.

        Returns:
            True if shutdown requested or max runtime exceeded
        """
        if self._shutdown_requested:
            return True

        if self._start_time:
            elapsed = time.time() - self._start_time
            if elapsed >= self.settings.max_runtime_seconds:
                logger.warning(
                    "Max runtime exceeded",
                    elapsed=elapsed,
                    max_runtime=self.settings.max_runtime_seconds,
                )
                return True

        return False

    def _setup_signal_handlers(self) -> None:
        """Set up handlers for graceful shutdown."""

        def handle_signal(signum, frame):
            logger.info("Received signal, requesting shutdown", signal=signum)
            self._shutdown_requested = True

        signal.signal(signal.SIGTERM, handle_signal)
        signal.signal(signal.SIGINT, handle_signal)

    def _log_progress(self, stats: RunStatistics) -> None:
        """Log progress during processing."""
        logger.info(
            "Progress",
            scanned=stats.threads_scanned,
            skipped_cached=stats.threads_skipped_cached,
            skipped_too_new=stats.threads_skipped_too_new,
            deleted=stats.threads_deleted,
            preserved_label=stats.threads_preserved_by_label,
            preserved_label_days=stats.threads_preserved_by_label_days,
            preserved_contact=stats.threads_preserved_by_contact,
            errors=stats.threads_errored,
        )

    def _log_summary(self, stats: RunStatistics) -> None:
        """Log summary at end of run."""
        logger.info(
            "Cleanup complete",
            dry_run=stats.dry_run,
            cache_enabled=stats.cache_enabled,
            duration_seconds=stats.duration_seconds,
            threads_scanned=stats.threads_scanned,
            threads_skipped_cached=stats.threads_skipped_cached,
            threads_skipped_too_new=stats.threads_skipped_too_new,
            threads_deleted=stats.threads_deleted,
            threads_preserved_by_label=stats.threads_preserved_by_label,
            threads_preserved_by_label_days=stats.threads_preserved_by_label_days,
            threads_preserved_by_contact=stats.threads_preserved_by_contact,
            threads_preserved_total=stats.threads_preserved_total,
            threads_errored=stats.threads_errored,
            contact_from=stats.contact_location_stats.from_count,
            contact_to=stats.contact_location_stats.to_count,
            contact_cc=stats.contact_location_stats.cc_count,
            contact_bcc=stats.contact_location_stats.bcc_count,
        )

    def _send_webhook(
        self, stats: RunStatistics, error: Optional[str] = None
    ) -> None:
        """Send webhook notification if configured.

        Args:
            stats: Run statistics
            error: Optional error message
        """
        if not self.settings.webhook_url:
            return

        payload = WebhookPayload(
            status="failure" if error else "success",
            statistics=stats,
            error_message=error,
        )

        try:
            response = requests.post(
                self.settings.webhook_url,
                json=payload.model_dump(),
                headers={"Content-Type": "application/json"},
                timeout=10,
            )
            response.raise_for_status()
            logger.debug(
                "Webhook sent",
                url=self.settings.webhook_url,
                status=response.status_code,
            )
        except Exception as e:
            logger.warning(
                "Webhook failed",
                url=self.settings.webhook_url,
                error=str(e),
            )
