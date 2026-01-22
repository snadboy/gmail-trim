"""Shared utilities for Google API clients."""

import time
from typing import Any

from googleapiclient.errors import HttpError

from gmail_cleanup.exceptions import ApiError, RateLimitError
from gmail_cleanup.logging_config import get_logger

logger = get_logger("api_utils")

# Retry configuration
MAX_RETRIES = 5
BASE_DELAY = 1.0
MAX_DELAY = 60.0
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class RetryableAPIClient:
    """Base class providing retry logic for Google API clients.

    Implements exponential backoff with configurable delays and retry limits.
    Handles rate limiting (429) and transient server errors (5xx).
    """

    def _execute_with_retry(self, request: Any) -> dict:
        """Execute an API request with exponential backoff.

        Args:
            request: Google API request object

        Returns:
            API response as dict

        Raises:
            RateLimitError: If rate limit exceeded after all retries
            ApiError: For other API errors or non-retryable status codes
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
                    self._log_retry(attempt + 1, delay, "Rate limited")
                else:
                    self._log_retry(attempt + 1, delay, f"API error (status {status})")

                time.sleep(delay)
                delay = min(delay * 2, MAX_DELAY)

        # All retries exhausted
        if last_error and last_error.resp.status == 429:
            raise RateLimitError(retry_after=int(delay))
        raise ApiError(f"API request failed after {MAX_RETRIES} attempts: {last_error}")

    def _log_retry(self, attempt: int, delay: float, reason: str) -> None:
        """Log retry attempt. Subclasses can override for custom logging.

        Args:
            attempt: Current attempt number (1-indexed)
            delay: Delay in seconds before next retry
            reason: Reason for retry (e.g., "Rate limited", "API error")
        """
        logger.warning(
            reason,
            attempt=attempt,
            retry_after=delay,
        )
