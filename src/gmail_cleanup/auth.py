"""OAuth2 authentication handling for Google APIs."""

import os
import platform
from pathlib import Path
from typing import Optional

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from gmail_cleanup.exceptions import (
    AuthenticationError,
    ConfigurationError,
    TokenExpiredError,
    TokenNotFoundError,
)
from gmail_cleanup.logging_config import get_logger

# Scopes required for Gmail and Contacts access
SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",  # Read + trash
    "https://www.googleapis.com/auth/contacts.readonly",  # Read contact groups
]

# Read-only scopes for dry-run only mode (optional future use)
READONLY_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/contacts.readonly",
]

logger = get_logger("auth")


def get_credentials(
    credentials_path: Path,
    token_path: Path,
    interactive: bool = False,
) -> Credentials:
    """Load or refresh OAuth credentials.

    Args:
        credentials_path: Path to OAuth client credentials JSON
        token_path: Path to store/load the token
        interactive: If True, run OAuth flow if token missing/invalid

    Returns:
        Valid Google OAuth credentials

    Raises:
        TokenNotFoundError: If token doesn't exist and not interactive
        TokenExpiredError: If token expired and refresh fails
        ConfigurationError: If credentials file is missing
        AuthenticationError: If authentication fails for other reasons
    """
    creds: Optional[Credentials] = None

    # Try to load existing token
    if token_path.exists():
        try:
            creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
            logger.debug("Loaded existing token", token_path=str(token_path))
        except Exception as e:
            logger.warning("Failed to load token file", error=str(e))
            creds = None

    # Check if credentials are valid
    if creds and creds.valid:
        return creds

    # Try to refresh if we have a refresh token
    if creds and creds.expired and creds.refresh_token:
        try:
            logger.info("Refreshing expired token")
            creds.refresh(Request())
            _save_token(creds, token_path)
            logger.info("Token refreshed successfully")
            return creds
        except Exception as e:
            logger.warning("Token refresh failed", error=str(e))
            if not interactive:
                raise TokenExpiredError(
                    f"Token expired and refresh failed: {e}. "
                    "Run 'gmail-cleanup auth' to re-authenticate."
                )

    # No valid credentials - need to authenticate
    if not interactive:
        raise TokenNotFoundError(
            f"No valid token found at {token_path}. "
            "Run 'gmail-cleanup auth' to authenticate."
        )

    # Run OAuth flow
    return run_oauth_flow(credentials_path, token_path)


def run_oauth_flow(credentials_path: Path, token_path: Path) -> Credentials:
    """Run the OAuth consent flow to get new credentials.

    Args:
        credentials_path: Path to OAuth client credentials JSON
        token_path: Path to save the token

    Returns:
        New OAuth credentials

    Raises:
        ConfigurationError: If credentials file is missing
        AuthenticationError: If flow fails
    """
    if not credentials_path.exists():
        raise ConfigurationError(
            f"Credentials file not found: {credentials_path}. "
            "Download OAuth client credentials from Google Cloud Console."
        )

    logger.info("Starting OAuth consent flow", credentials_path=str(credentials_path))

    try:
        flow = InstalledAppFlow.from_client_secrets_file(str(credentials_path), SCOPES)

        # Run local server for OAuth callback
        creds = flow.run_local_server(
            port=0,  # Use any available port
            prompt="consent",
            success_message="Authentication successful! You can close this window.",
        )

        _save_token(creds, token_path)
        logger.info("Authentication successful", token_path=str(token_path))
        return creds

    except Exception as e:
        raise AuthenticationError(f"OAuth flow failed: {e}")


def _save_token(creds: Credentials, token_path: Path) -> None:
    """Save credentials to token file with restricted permissions.

    Args:
        creds: Credentials to save
        token_path: Path to save token
    """
    token_path.parent.mkdir(parents=True, exist_ok=True)

    # Write token
    with open(token_path, "w") as f:
        f.write(creds.to_json())

    # Set restrictive permissions (Unix-like systems only)
    # Windows uses different permission model (ACLs)
    if platform.system() != "Windows":
        os.chmod(token_path, 0o600)
        logger.debug("Token saved with 600 permissions", token_path=str(token_path))
    else:
        logger.debug("Token saved (permissions not set on Windows)", token_path=str(token_path))


def verify_credentials(creds: Credentials) -> dict:
    """Verify credentials and return user info.

    Args:
        creds: Credentials to verify

    Returns:
        Dict with email and other user info
    """
    from googleapiclient.discovery import build

    try:
        service = build("oauth2", "v2", credentials=creds)
        user_info = service.userinfo().get().execute()
        return {
            "email": user_info.get("email"),
            "name": user_info.get("name"),
            "verified": user_info.get("verified_email", False),
        }
    except Exception as e:
        raise AuthenticationError(f"Failed to verify credentials: {e}")
