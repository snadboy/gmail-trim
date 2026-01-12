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
from gmail_cleanup.models import ThreadInfo, ThreadStatus

logger = get_logger("gmail_client")

# Retry configuration
MAX_RETRIES = 5
BASE_DELAY = 1.0
MAX_DELAY = 60.0
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class GmailClient:
    """Client for Gmail API operations."""

    def __init__(self, credentials: Credentials):
        """Initialize Gmail client.

        Args:
            credentials: Valid Google OAuth credentials
        """
        self.service = build("gmail", "v1", credentials=credentials)
        self._label_cache: Optional[dict] = None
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
        logger.debug("Loaded labels", count=len(self._label_cache))
        return self._label_cache

    def verify_label_exists(self, label_name: str) -> str:
        """Verify a label exists and return its ID.

        Args:
            label_name: Name of the label to verify

        Returns:
            Label ID

        Raises:
            LabelNotFoundError: If label doesn't exist
        """
        labels = self.get_labels()
        if label_name not in labels:
            raise LabelNotFoundError(label_name)
        return labels[label_name]

    def search_threads(
        self,
        days_threshold: int,
        keep_label: str,
        batch_size: int = 100,
        max_results: Optional[int] = None,
    ) -> Iterator[str]:
        """Search for threads matching cleanup criteria.

        Args:
            days_threshold: Find emails older than this many days
            keep_label: Label that preserves emails (excluded from search)
            batch_size: Number of results per API call
            max_results: Maximum total results to return

        Yields:
            Thread IDs matching the search criteria
        """
        # Build search query
        query = f"older_than:{days_threshold}d -label:{keep_label} -in:trash -in:spam"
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

        # Extract info from first message
        first_msg = messages[0]
        headers = {
            h["name"].lower(): h["value"]
            for h in first_msg.get("payload", {}).get("headers", [])
        }

        # Get subject
        subject = headers.get("subject", "(no subject)")

        # Get date
        date_str = headers.get("date", "")
        try:
            parsed = email.utils.parsedate_to_datetime(date_str)
            date = parsed
        except Exception:
            # Fall back to internal date
            internal_date = int(first_msg.get("internalDate", 0)) / 1000
            date = datetime.fromtimestamp(internal_date)

        # Get labels
        labels = first_msg.get("labelIds", [])

        # Extract all email addresses from all messages
        addresses: Set[str] = set()
        for msg in messages:
            msg_headers = {
                h["name"].lower(): h["value"]
                for h in msg.get("payload", {}).get("headers", [])
            }
            for field in ["from", "to", "cc", "bcc"]:
                if field in msg_headers:
                    addresses.update(self._extract_emails(msg_headers[field]))

        return ThreadInfo(
            id=thread_id,
            subject=subject[:100] if subject else None,
            snippet=result.get("snippet", "")[:100],
            date=date,
            labels=labels,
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
