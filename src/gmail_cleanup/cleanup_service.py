"""Core cleanup service orchestrating the email cleanup process."""

import signal
import time
from datetime import datetime
from typing import Optional, Set

import httplib2

from gmail_cleanup.config import Settings
from gmail_cleanup.contacts_client import ContactsClient
from gmail_cleanup.exceptions import GmailCleanupError
from gmail_cleanup.gmail_client import GmailClient
from gmail_cleanup.logging_config import get_logger
from gmail_cleanup.models import RunStatistics, ThreadInfo, ThreadStatus, WebhookPayload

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
        self._shutdown_requested = False
        self._start_time: Optional[float] = None

    def run(self) -> RunStatistics:
        """Execute the cleanup process.

        Returns:
            Statistics about the cleanup run
        """
        stats = RunStatistics(
            started_at=datetime.now(),
            dry_run=self.settings.dry_run,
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
            )

            # Verify keep label exists
            self.gmail.verify_label_exists(self.settings.keep_label)
            logger.info("Verified keep label exists", label=self.settings.keep_label)

            # Load keeper emails
            self._load_keeper_emails()

            # Process threads
            self._process_threads(stats)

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
        )

        for thread_id in thread_ids:
            # Check for shutdown
            if self._should_stop():
                logger.info("Shutdown requested, stopping gracefully")
                break

            try:
                thread_info = self.gmail.get_thread_info(thread_id)
                stats.threads_scanned += 1

                # Determine if thread should be preserved
                status = self._determine_status(thread_info)
                thread_info.status = status

                if status == ThreadStatus.PRESERVED_BY_LABEL:
                    stats.threads_preserved_by_label += 1
                    logger.debug(
                        "Thread preserved by label",
                        thread_id=thread_id,
                        subject=thread_info.subject,
                    )
                elif status == ThreadStatus.PRESERVED_BY_CONTACT:
                    stats.threads_preserved_by_contact += 1
                    logger.debug(
                        "Thread preserved by contact",
                        thread_id=thread_id,
                        subject=thread_info.subject,
                    )
                else:
                    # Delete the thread
                    self._delete_thread(thread_info, stats)

                # Log progress periodically
                if stats.threads_scanned % 100 == 0:
                    self._log_progress(stats)

            except Exception as e:
                logger.error(
                    "Error processing thread",
                    thread_id=thread_id,
                    error=str(e),
                )
                stats.threads_errored += 1

    def _determine_status(self, thread_info: ThreadInfo) -> ThreadStatus:
        """Determine if a thread should be preserved.

        Args:
            thread_info: Thread information

        Returns:
            ThreadStatus indicating preservation reason or pending deletion
        """
        # Check for keep label (shouldn't happen since we exclude in search,
        # but double-check)
        keep_label_id = self.gmail.get_labels().get(self.settings.keep_label)
        if keep_label_id and keep_label_id in thread_info.labels:
            return ThreadStatus.PRESERVED_BY_LABEL

        # Check if any address is in keeper contacts
        if self._keeper_emails:
            for address in thread_info.addresses:
                if address in self._keeper_emails:
                    return ThreadStatus.PRESERVED_BY_CONTACT

        return ThreadStatus.PENDING

    def _delete_thread(self, thread_info: ThreadInfo, stats: RunStatistics) -> None:
        """Delete or trash a thread.

        Args:
            thread_info: Thread to delete
            stats: Statistics to update
        """
        if self.settings.dry_run:
            logger.info(
                "Would delete thread (dry run)",
                thread_id=thread_info.id,
                subject=thread_info.subject,
                date=thread_info.date.isoformat(),
                message_count=thread_info.message_count,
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
            deleted=stats.threads_deleted,
            preserved_label=stats.threads_preserved_by_label,
            preserved_contact=stats.threads_preserved_by_contact,
            errors=stats.threads_errored,
        )

    def _log_summary(self, stats: RunStatistics) -> None:
        """Log summary at end of run."""
        logger.info(
            "Cleanup complete",
            dry_run=stats.dry_run,
            duration_seconds=stats.duration_seconds,
            threads_scanned=stats.threads_scanned,
            threads_deleted=stats.threads_deleted,
            threads_preserved_by_label=stats.threads_preserved_by_label,
            threads_preserved_by_contact=stats.threads_preserved_by_contact,
            threads_preserved_total=stats.threads_preserved_total,
            threads_errored=stats.threads_errored,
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
            http = httplib2.Http()
            response, content = http.request(
                self.settings.webhook_url,
                method="POST",
                body=payload.model_dump_json(),
                headers={"Content-Type": "application/json"},
            )
            logger.debug(
                "Webhook sent",
                url=self.settings.webhook_url,
                status=response.status,
            )
        except Exception as e:
            logger.warning(
                "Webhook failed",
                url=self.settings.webhook_url,
                error=str(e),
            )
