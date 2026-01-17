"""Gmail API client wrapper."""

import email.utils
import re
import time
from datetime import datetime
from typing import Iterator, List, Optional, Set

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from gmail_cleanup.exceptions import ApiError, LabelNotFoundError, RateLimitError
from gmail_cleanup.logging_config import get_logger
from gmail_cleanup.models import ThreadAddresses, ThreadInfo, ThreadStatus

logger = get_logger("gmail_client")

# Retry configuration
MAX_RETRIES = 5
BASE_DELAY = 1.0
MAX_DELAY = 60.0
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


def build_search_query(
    days_threshold: int,
    keep_label: str,
    exclude_starred: bool = False,
    exclude_important: bool = False,
    exclude_with_attachments: bool = False,
    max_email_size: Optional[str] = None,
    exclude_labels: Optional[List[str]] = None,
    include_only_labels: Optional[List[str]] = None,
    keep_days_labels: Optional[dict] = None,
) -> str:
    """Build Gmail search query with all exclusions.

    Args:
        days_threshold: Find emails older than this many days
        keep_label: Label that preserves emails (excluded from search)
        exclude_starred: Exclude starred emails
        exclude_important: Exclude emails marked as important
        exclude_with_attachments: Exclude emails with attachments
        max_email_size: Only process emails smaller than this (e.g., '5M')
        exclude_labels: Additional labels to exclude
        include_only_labels: If set, only process emails with these labels
        keep_days_labels: Dict mapping KEEP_* label names to retention days.
            If provided, builds compound query where each label has its own
            age threshold. E.g., {"KEEP_7D": 7, "KEEP_1M": 30}

    Returns:
        Gmail search query string
    """
    # Build common exclusions that apply to all parts of the query
    common_exclusions = []
    common_exclusions.append("-in:trash")
    common_exclusions.append("-in:spam")

    if exclude_starred:
        common_exclusions.append("-is:starred")

    if exclude_important:
        common_exclusions.append("-is:important")

    if exclude_with_attachments:
        common_exclusions.append("-has:attachment")

    if max_email_size:
        common_exclusions.append(f"smaller:{max_email_size}")

    if exclude_labels:
        for label in exclude_labels:
            if " " in label:
                common_exclusions.append(f'-label:"{label}"')
            else:
                common_exclusions.append(f"-label:{label}")

    # Build include_only clause if specified
    include_clause = ""
    if include_only_labels:
        label_clauses = []
        for label in include_only_labels:
            if " " in label:
                label_clauses.append(f'label:"{label}"')
            else:
                label_clauses.append(f"label:{label}")
        if label_clauses:
            include_clause = f" ({' OR '.join(label_clauses)})"

    common_str = " ".join(common_exclusions)

    # If no keep_days_labels, use simple query (backward compatible)
    if not keep_days_labels:
        parts = [f"older_than:{days_threshold}d"]
        parts.append(f"-label:{keep_label}")
        parts.extend(common_exclusions)
        if include_clause:
            parts.append(include_clause.strip())
        return " ".join(parts)

    # Build compound OR query for dynamic KEEP_* label retention
    # Structure:
    # (older_than:30d -label:KEEP -label:KEEP_7D -label:KEEP_14D ...)
    # OR (older_than:7d label:KEEP_7D)
    # OR (older_than:14d label:KEEP_14D)
    # ...

    # Part 1: Base query - emails without any KEEP* labels
    base_parts = [f"older_than:{days_threshold}d"]
    base_parts.append(f"-label:{keep_label}")
    # Exclude all KEEP_* labels from base query
    for label_name in keep_days_labels.keys():
        if " " in label_name:
            base_parts.append(f'-label:"{label_name}"')
        else:
            base_parts.append(f"-label:{label_name}")
    base_parts.append(common_str)
    if include_clause:
        base_parts.append(include_clause.strip())
    base_query = f"({' '.join(base_parts)})"

    # Part 2: Individual KEEP_* label queries with their specific age thresholds
    label_queries = []
    for label_name, retention_days in keep_days_labels.items():
        # This finds emails WITH this label that are PAST their retention period
        if " " in label_name:
            label_clause = f'label:"{label_name}"'
        else:
            label_clause = f"label:{label_name}"
        # older_than uses > (strictly greater), so retention_days finds emails older than retention
        label_query_parts = [f"older_than:{retention_days}d", label_clause]
        label_query_parts.append(common_str)
        if include_clause:
            label_query_parts.append(include_clause.strip())
        label_queries.append(f"({' '.join(label_query_parts)})")

    # Combine with OR
    all_queries = [base_query] + label_queries
    return " OR ".join(all_queries)


class GmailClient:
    """Client for Gmail API operations."""

    def __init__(self, credentials: Credentials):
        """Initialize Gmail client.

        Args:
            credentials: Valid Google OAuth credentials
        """
        self.service = build("gmail", "v1", credentials=credentials)
        self._label_cache: Optional[dict] = None
        self._label_id_to_name: Optional[dict] = None
        self._label_lower_to_actual: Optional[dict] = None
        logger.debug("Gmail client initialized")

    def get_labels(self) -> dict[str, str]:
        """Get all Gmail labels.

        Returns:
            Dict mapping label name to label ID
        """
        if self._label_cache is not None:
            return self._label_cache

        result = self._execute_with_retry(
            self.service.users().labels().list(userId="me")
        )

        labels = result.get("labels", [])
        self._label_cache = {label["name"]: label["id"] for label in labels}
        self._label_id_to_name = {label["id"]: label["name"] for label in labels}
        self._label_lower_to_actual = {name.lower(): name for name in self._label_cache}
        logger.debug("Loaded labels", count=len(self._label_cache))
        return self._label_cache

    def get_label_name(self, label_id: str) -> Optional[str]:
        """Get label name from label ID.

        Args:
            label_id: Gmail label ID

        Returns:
            Label name or None if not found
        """
        if self._label_id_to_name is None:
            self.get_labels()
        return self._label_id_to_name.get(label_id)

    def get_label_id(self, label_name: str) -> Optional[str]:
        """Get label ID by name (case-insensitive).

        Args:
            label_name: Name of the label

        Returns:
            Label ID or None if not found
        """
        labels = self.get_labels()
        # Try exact match first
        if label_name in labels:
            return labels[label_name]
        # Fall back to case-insensitive match
        actual_name = self._label_lower_to_actual.get(label_name.lower())
        return labels.get(actual_name) if actual_name else None

    def verify_label_exists(self, label_name: str) -> str:
        """Verify a label exists and return its ID (case-insensitive).

        Args:
            label_name: Name of the label to verify

        Returns:
            Label ID

        Raises:
            LabelNotFoundError: If label doesn't exist
        """
        label_id = self.get_label_id(label_name)
        if label_id is None:
            raise LabelNotFoundError(label_name)
        return label_id

    def count_threads_with_label(self, label_name: str) -> int:
        """Count threads that have a specific label.

        Args:
            label_name: Name of the label to count

        Returns:
            Number of threads with the label (capped at 500 for performance)
        """
        query = f"label:{label_name}"
        result = self._execute_with_retry(
            self.service.users().threads().list(
                userId="me",
                q=query,
                maxResults=500,
            )
        )
        threads = result.get("threads", [])
        return len(threads)

    def search_threads(
        self,
        days_threshold: int,
        keep_label: str,
        batch_size: int = 100,
        max_results: Optional[int] = None,
        exclude_starred: bool = False,
        exclude_important: bool = False,
        exclude_with_attachments: bool = False,
        max_email_size: Optional[str] = None,
        exclude_labels: Optional[List[str]] = None,
        include_only_labels: Optional[List[str]] = None,
        keep_days_labels: Optional[dict] = None,
    ) -> Iterator[str]:
        """Search for threads matching cleanup criteria.

        Args:
            days_threshold: Find emails older than this many days
            keep_label: Label that preserves emails (excluded from search)
            batch_size: Number of results per API call
            max_results: Maximum total results to return
            exclude_starred: Exclude starred emails
            exclude_important: Exclude emails marked as important
            exclude_with_attachments: Exclude emails with attachments
            max_email_size: Only process emails smaller than this (e.g., '5M')
            exclude_labels: Additional labels to exclude
            include_only_labels: If set, only process emails with these labels
            keep_days_labels: Dict mapping KEEP_* label names to retention days.
                If provided, builds compound query where each label has its own
                age threshold for absolute retention from email date.

        Yields:
            Thread IDs matching the search criteria
        """
        # Build search query using the query builder
        query = build_search_query(
            days_threshold=days_threshold,
            keep_label=keep_label,
            exclude_starred=exclude_starred,
            exclude_important=exclude_important,
            exclude_with_attachments=exclude_with_attachments,
            max_email_size=max_email_size,
            exclude_labels=exclude_labels,
            include_only_labels=include_only_labels,
            keep_days_labels=keep_days_labels,
        )
        logger.info("Searching threads", query=query)

        page_token = None
        total_yielded = 0

        while True:
            # Check max results
            if max_results and total_yielded >= max_results:
                break

            # Calculate batch size for this request
            request_size = batch_size
            if max_results:
                request_size = min(batch_size, max_results - total_yielded)

            result = self._execute_with_retry(
                self.service.users()
                .threads()
                .list(
                    userId="me",
                    q=query,
                    maxResults=request_size,
                    pageToken=page_token,
                )
            )

            threads = result.get("threads", [])
            if not threads:
                break

            for thread in threads:
                yield thread["id"]
                total_yielded += 1
                if max_results and total_yielded >= max_results:
                    break

            page_token = result.get("nextPageToken")
            if not page_token:
                break

        logger.info("Search complete", total_threads=total_yielded)

    def get_thread_info(self, thread_id: str) -> ThreadInfo:
        """Get detailed information about a thread.

        Args:
            thread_id: Gmail thread ID

        Returns:
            ThreadInfo with extracted data
        """
        result = self._execute_with_retry(
            self.service.users()
            .threads()
            .get(userId="me", id=thread_id, format="metadata")
        )

        messages = result.get("messages", [])
        if not messages:
            return ThreadInfo(
                id=thread_id,
                date=datetime.now(),
                status=ThreadStatus.ERROR,
            )

        # Extract subject from first message
        first_msg = messages[0]
        first_headers = {
            h["name"].lower(): h["value"]
            for h in first_msg.get("payload", {}).get("headers", [])
        }
        subject = first_headers.get("subject", "(no subject)")

        # Get date from LAST message (newest) for aging purposes
        last_msg = messages[-1]
        last_headers = {
            h["name"].lower(): h["value"]
            for h in last_msg.get("payload", {}).get("headers", [])
        }
        date_str = last_headers.get("date", "")
        try:
            parsed = email.utils.parsedate_to_datetime(date_str)
            date = parsed
        except Exception:
            # Fall back to internal date
            internal_date = int(last_msg.get("internalDate", 0)) / 1000
            date = datetime.fromtimestamp(internal_date)

        # Get labels (IDs) - collect from all messages
        label_ids: Set[str] = set()
        for msg in messages:
            label_ids.update(msg.get("labelIds", []))
        labels = list(label_ids)

        # Convert label IDs to names
        label_names = []
        for label_id in labels:
            name = self.get_label_name(label_id)
            if name:
                label_names.append(name)

        # Extract all email addresses from all messages, organized by location
        addresses = ThreadAddresses()
        for msg in messages:
            msg_headers = {
                h["name"].lower(): h["value"]
                for h in msg.get("payload", {}).get("headers", [])
            }
            if "from" in msg_headers:
                addresses.from_addresses.update(
                    self._extract_emails(msg_headers["from"])
                )
            if "to" in msg_headers:
                addresses.to_addresses.update(
                    self._extract_emails(msg_headers["to"])
                )
            if "cc" in msg_headers:
                addresses.cc_addresses.update(
                    self._extract_emails(msg_headers["cc"])
                )
            if "bcc" in msg_headers:
                addresses.bcc_addresses.update(
                    self._extract_emails(msg_headers["bcc"])
                )

        return ThreadInfo(
            id=thread_id,
            subject=subject[:100] if subject else None,
            snippet=result.get("snippet", "")[:100],
            date=date,
            labels=labels,
            label_names=label_names,
            addresses=addresses,
            message_count=len(messages),
        )

    def trash_thread(self, thread_id: str) -> bool:
        """Move a thread to trash.

        Args:
            thread_id: Gmail thread ID

        Returns:
            True if successful
        """
        try:
            self._execute_with_retry(
                self.service.users().threads().trash(userId="me", id=thread_id)
            )
            logger.debug("Trashed thread", thread_id=thread_id)
            return True
        except Exception as e:
            logger.error("Failed to trash thread", thread_id=thread_id, error=str(e))
            return False

    def delete_thread(self, thread_id: str) -> bool:
        """Permanently delete a thread.

        Args:
            thread_id: Gmail thread ID

        Returns:
            True if successful
        """
        try:
            self._execute_with_retry(
                self.service.users().threads().delete(userId="me", id=thread_id)
            )
            logger.debug("Deleted thread", thread_id=thread_id)
            return True
        except Exception as e:
            logger.error("Failed to delete thread", thread_id=thread_id, error=str(e))
            return False

    def _extract_emails(self, header_value: str) -> List[str]:
        """Extract email addresses from a header value.

        Args:
            header_value: Raw header value (may contain names and multiple addresses)

        Returns:
            List of normalized email addresses
        """
        # Parse addresses using email.utils
        addresses = []
        try:
            # Handle comma-separated addresses
            for addr in header_value.split(","):
                addr = addr.strip()
                if not addr:
                    continue
                # Parse "Name <email>" format
                _, email_addr = email.utils.parseaddr(addr)
                if email_addr:
                    addresses.append(email_addr.lower().strip())
        except Exception:
            # Fallback: use regex to find email-like strings
            pattern = r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}"
            addresses = [m.lower() for m in re.findall(pattern, header_value)]

        return addresses

    def _execute_with_retry(self, request):
        """Execute an API request with exponential backoff.

        Args:
            request: Google API request object

        Returns:
            API response

        Raises:
            RateLimitError: If rate limit exceeded after all retries
            ApiError: For other API errors
        """
        last_error = None
        delay = BASE_DELAY

        for attempt in range(MAX_RETRIES):
            try:
                return request.execute()
            except HttpError as e:
                last_error = e
                status = e.resp.status

                if status not in RETRYABLE_STATUS_CODES:
                    raise ApiError(str(e), status_code=status)

                if status == 429:
                    # Rate limited - check for Retry-After header
                    retry_after = e.resp.get("Retry-After")
                    if retry_after:
                        delay = int(retry_after)
                    logger.warning(
                        "Rate limited",
                        attempt=attempt + 1,
                        retry_after=delay,
                    )
                else:
                    logger.warning(
                        "API error, retrying",
                        attempt=attempt + 1,
                        status=status,
                        delay=delay,
                    )

                time.sleep(delay)
                delay = min(delay * 2, MAX_DELAY)

        # All retries exhausted
        if last_error and last_error.resp.status == 429:
            raise RateLimitError(retry_after=int(delay))
        raise ApiError(f"API request failed after {MAX_RETRIES} attempts: {last_error}")
