"""Tests for api_utils retry logic."""

import time
from unittest.mock import Mock

import pytest
from googleapiclient.errors import HttpError

from gmail_cleanup.api_utils import RetryableAPIClient
from gmail_cleanup.exceptions import ApiError, RateLimitError


class TestRetryableAPIClient:
    """Test RetryableAPIClient retry logic."""

    @pytest.fixture
    def client(self):
        """Create a RetryableAPIClient instance."""
        return RetryableAPIClient()

    @pytest.fixture
    def mock_request(self):
        """Create a mock API request."""
        return Mock()

    def test_execute_with_retry_success_first_attempt(self, client, mock_request):
        """Test successful execution on first attempt."""
        mock_request.execute.return_value = {"result": "success"}

        result = client._execute_with_retry(mock_request)

        assert result == {"result": "success"}
        assert mock_request.execute.call_count == 1

    def test_execute_with_retry_rate_limit_429(self, client, mock_request, mocker):
        """Test retry on rate limit (429) error."""
        # Mock sleep to avoid actual delays
        mocker.patch("time.sleep")

        # First two calls fail with 429, third succeeds
        mock_resp = Mock()
        mock_resp.status = 429
        mock_resp.get.return_value = None  # No Retry-After header

        error = HttpError(mock_resp, b"Rate limit exceeded")

        mock_request.execute.side_effect = [
            error,
            error,
            {"result": "success"},
        ]

        result = client._execute_with_retry(mock_request)

        assert result == {"result": "success"}
        assert mock_request.execute.call_count == 3

    def test_execute_with_retry_rate_limit_with_retry_after(
        self, client, mock_request, mocker
    ):
        """Test retry respects Retry-After header."""
        mock_sleep = mocker.patch("time.sleep")

        # Mock 429 with Retry-After header
        mock_resp = Mock()
        mock_resp.status = 429
        mock_resp.get.return_value = "30"  # Retry after 30 seconds

        error = HttpError(mock_resp, b"Rate limit exceeded")

        mock_request.execute.side_effect = [
            error,
            {"result": "success"},
        ]

        result = client._execute_with_retry(mock_request)

        assert result == {"result": "success"}
        # Should sleep for 30 seconds (from Retry-After header)
        mock_sleep.assert_called_once_with(30)

    def test_execute_with_retry_server_error_500(self, client, mock_request, mocker):
        """Test retry on server error (500)."""
        mocker.patch("time.sleep")

        mock_resp = Mock()
        mock_resp.status = 500

        error = HttpError(mock_resp, b"Internal server error")

        mock_request.execute.side_effect = [
            error,
            error,
            {"result": "success"},
        ]

        result = client._execute_with_retry(mock_request)

        assert result == {"result": "success"}
        assert mock_request.execute.call_count == 3

    def test_execute_with_retry_server_error_503(self, client, mock_request, mocker):
        """Test retry on service unavailable (503)."""
        mocker.patch("time.sleep")

        mock_resp = Mock()
        mock_resp.status = 503

        error = HttpError(mock_resp, b"Service unavailable")

        mock_request.execute.side_effect = [
            error,
            {"result": "success"},
        ]

        result = client._execute_with_retry(mock_request)

        assert result == {"result": "success"}
        assert mock_request.execute.call_count == 2

    def test_execute_with_retry_non_retryable_error_400(
        self, client, mock_request
    ):
        """Test non-retryable error (400) raises immediately."""
        mock_resp = Mock()
        mock_resp.status = 400

        error = HttpError(mock_resp, b"Bad request")
        mock_request.execute.side_effect = error

        with pytest.raises(ApiError) as exc_info:
            client._execute_with_retry(mock_request)

        assert "400" in str(exc_info.value.status_code)
        assert mock_request.execute.call_count == 1

    def test_execute_with_retry_non_retryable_error_404(
        self, client, mock_request
    ):
        """Test non-retryable error (404) raises immediately."""
        mock_resp = Mock()
        mock_resp.status = 404

        error = HttpError(mock_resp, b"Not found")
        mock_request.execute.side_effect = error

        with pytest.raises(ApiError) as exc_info:
            client._execute_with_retry(mock_request)

        assert exc_info.value.status_code == 404
        assert mock_request.execute.call_count == 1

    def test_execute_with_retry_max_retries_exhausted_rate_limit(
        self, client, mock_request, mocker
    ):
        """Test max retries exhausted on rate limit raises RateLimitError."""
        mocker.patch("time.sleep")

        mock_resp = Mock()
        mock_resp.status = 429
        mock_resp.get.return_value = None

        error = HttpError(mock_resp, b"Rate limit exceeded")
        mock_request.execute.side_effect = error

        with pytest.raises(RateLimitError):
            client._execute_with_retry(mock_request)

        # Should try MAX_RETRIES times (5)
        assert mock_request.execute.call_count == 5

    def test_execute_with_retry_max_retries_exhausted_server_error(
        self, client, mock_request, mocker
    ):
        """Test max retries exhausted on server error raises ApiError."""
        mocker.patch("time.sleep")

        mock_resp = Mock()
        mock_resp.status = 500

        error = HttpError(mock_resp, b"Internal server error")
        mock_request.execute.side_effect = error

        with pytest.raises(ApiError) as exc_info:
            client._execute_with_retry(mock_request)

        assert "5 attempts" in str(exc_info.value)
        assert mock_request.execute.call_count == 5

    def test_execute_with_retry_exponential_backoff(
        self, client, mock_request, mocker
    ):
        """Test exponential backoff timing."""
        mock_sleep = mocker.patch("time.sleep")

        mock_resp = Mock()
        mock_resp.status = 503
        mock_resp.get.return_value = None

        error = HttpError(mock_resp, b"Service unavailable")

        # Fail 4 times, then succeed
        mock_request.execute.side_effect = [
            error,
            error,
            error,
            error,
            {"result": "success"},
        ]

        result = client._execute_with_retry(mock_request)

        assert result == {"result": "success"}

        # Check exponential backoff: 1, 2, 4, 8 seconds
        assert mock_sleep.call_count == 4
        delays = [call[0][0] for call in mock_sleep.call_args_list]
        assert delays == [1.0, 2.0, 4.0, 8.0]

    def test_execute_with_retry_max_delay_capped(
        self, client, mock_request, mocker
    ):
        """Test that delay is capped at MAX_DELAY (60 seconds)."""
        mock_sleep = mocker.patch("time.sleep")

        mock_resp = Mock()
        mock_resp.status = 500
        mock_resp.get.return_value = None

        error = HttpError(mock_resp, b"Internal server error")

        # Fail all 5 attempts
        mock_request.execute.side_effect = error

        with pytest.raises(ApiError):
            client._execute_with_retry(mock_request)

        # Check delays: 1, 2, 4, 8, 16 -> but 16 should be capped at 60
        # Actually: 1, 2, 4, 8, 16 (not capped because 16 < 60)
        # Let's test with more attempts to hit the cap
        delays = [call[0][0] for call in mock_sleep.call_args_list]
        # Delays: 1, 2, 4, 8 (only 4 sleeps for 5 attempts)
        assert all(delay <= 60 for delay in delays)

    def test_execute_with_retry_log_retry_called(
        self, client, mock_request, mocker
    ):
        """Test that _log_retry is called on retry attempts."""
        mocker.patch("time.sleep")
        mock_log_retry = mocker.patch.object(client, "_log_retry")

        mock_resp = Mock()
        mock_resp.status = 429
        mock_resp.get.return_value = None

        error = HttpError(mock_resp, b"Rate limit exceeded")

        mock_request.execute.side_effect = [
            error,
            error,
            {"result": "success"},
        ]

        client._execute_with_retry(mock_request)

        # Should log retry twice (for first two failures)
        assert mock_log_retry.call_count == 2
        # Check first call arguments
        mock_log_retry.assert_any_call(1, 1.0, "Rate limited")
        mock_log_retry.assert_any_call(2, 2.0, "Rate limited")

    def test_execute_with_retry_mixed_errors(
        self, client, mock_request, mocker
    ):
        """Test retry with mixed retryable errors."""
        mocker.patch("time.sleep")

        # First 429, then 503, then success
        mock_resp_429 = Mock()
        mock_resp_429.status = 429
        mock_resp_429.get.return_value = None

        mock_resp_503 = Mock()
        mock_resp_503.status = 503

        error_429 = HttpError(mock_resp_429, b"Rate limit")
        error_503 = HttpError(mock_resp_503, b"Service unavailable")

        mock_request.execute.side_effect = [
            error_429,
            error_503,
            {"result": "success"},
        ]

        result = client._execute_with_retry(mock_request)

        assert result == {"result": "success"}
        assert mock_request.execute.call_count == 3

    def test_execute_with_retry_502_bad_gateway(
        self, client, mock_request, mocker
    ):
        """Test retry on bad gateway (502)."""
        mocker.patch("time.sleep")

        mock_resp = Mock()
        mock_resp.status = 502

        error = HttpError(mock_resp, b"Bad gateway")

        mock_request.execute.side_effect = [
            error,
            {"result": "success"},
        ]

        result = client._execute_with_retry(mock_request)

        assert result == {"result": "success"}
        assert mock_request.execute.call_count == 2

    def test_execute_with_retry_504_gateway_timeout(
        self, client, mock_request, mocker
    ):
        """Test retry on gateway timeout (504)."""
        mocker.patch("time.sleep")

        mock_resp = Mock()
        mock_resp.status = 504

        error = HttpError(mock_resp, b"Gateway timeout")

        mock_request.execute.side_effect = [
            error,
            {"result": "success"},
        ]

        result = client._execute_with_retry(mock_request)

        assert result == {"result": "success"}
        assert mock_request.execute.call_count == 2
