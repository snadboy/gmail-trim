"""Google Contacts (People) API client wrapper."""

from typing import Dict, List, Optional, Set

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from gmail_cleanup.api_utils import RetryableAPIClient
from gmail_cleanup.exceptions import ContactGroupNotFoundError
from gmail_cleanup.logging_config import get_logger
from gmail_cleanup.models import ContactGroup

logger = get_logger("contacts_client")


class ContactsClient(RetryableAPIClient):
    """Client for Google People API operations with automatic retry logic."""

    def __init__(self, credentials: Credentials):
        """Initialize Contacts client.

        Args:
            credentials: Valid Google OAuth credentials
        """
        self.service = build("people", "v1", credentials=credentials)
        self._groups_cache: Optional[Dict[str, ContactGroup]] = None
        self._keeper_emails_cache: Optional[Set[str]] = None
        logger.debug("Contacts client initialized")

    def _log_retry(self, attempt: int, delay: float, reason: str) -> None:
        """Log retry attempt with Contacts client context."""
        logger.warning(
            reason,
            attempt=attempt,
            retry_after=delay,
        )

    def list_contact_groups(self) -> List[ContactGroup]:
        """List all contact groups.

        Returns:
            List of ContactGroup objects
        """
        if self._groups_cache is not None:
            return list(self._groups_cache.values())

        result = self._execute_with_retry(
            self.service.contactGroups().list(pageSize=1000)
        )

        groups = []
        for group in result.get("contactGroups", []):
            # Skip system groups (they have groupType != USER_CONTACT_GROUP)
            if group.get("groupType") != "USER_CONTACT_GROUP":
                continue

            groups.append(
                ContactGroup(
                    resource_name=group["resourceName"],
                    name=group.get("name", ""),
                )
            )

        # Use lowercase keys for case-insensitive lookup
        self._groups_cache = {g.name.lower(): g for g in groups}
        logger.debug("Loaded contact groups", count=len(groups))
        return groups

    def get_group_by_name(self, group_name: str) -> ContactGroup:
        """Get a contact group by name.

        Args:
            group_name: Name of the contact group

        Returns:
            ContactGroup object

        Raises:
            ContactGroupNotFoundError: If group doesn't exist
        """
        # Ensure groups are loaded
        if self._groups_cache is None:
            self.list_contact_groups()

        # Case-insensitive lookup
        group_key = group_name.lower()
        if group_key not in self._groups_cache:
            raise ContactGroupNotFoundError(group_name)

        return self._groups_cache[group_key]

    def get_group_member_emails(self, group_name: str) -> Set[str]:
        """Get all email addresses for members of a contact group.

        Args:
            group_name: Name of the contact group

        Returns:
            Set of normalized email addresses

        Raises:
            ContactGroupNotFoundError: If group doesn't exist
        """
        group = self.get_group_by_name(group_name)

        # If we already have the emails cached
        if group.member_emails:
            return group.member_emails

        # Get group with member resource names
        result = self._execute_with_retry(
            self.service.contactGroups().get(
                resourceName=group.resource_name,
                maxMembers=1000,
            )
        )

        member_resource_names = result.get("memberResourceNames", [])
        if not member_resource_names:
            logger.info("Contact group is empty", group=group_name)
            return set()

        # Batch get member details
        emails = self._get_emails_for_people(member_resource_names)
        group.member_emails = emails

        logger.info(
            "Loaded contact group members",
            group=group_name,
            member_count=len(emails),
        )
        return emails

    def get_keeper_emails(self, group_names: List[str]) -> Set[str]:
        """Get all emails from multiple keeper groups (cached).

        Args:
            group_names: List of contact group names

        Returns:
            Set of all normalized email addresses from all groups
        """
        if self._keeper_emails_cache is not None:
            return self._keeper_emails_cache

        all_emails: Set[str] = set()
        for group_name in group_names:
            try:
                emails = self.get_group_member_emails(group_name)
                all_emails.update(emails)
            except ContactGroupNotFoundError:
                logger.warning("Keeper group not found", group=group_name)

        self._keeper_emails_cache = all_emails
        logger.info(
            "Loaded keeper emails",
            groups=group_names,
            total_emails=len(all_emails),
        )
        return all_emails

    def _get_emails_for_people(self, resource_names: List[str]) -> Set[str]:
        """Batch fetch email addresses for a list of people.

        Args:
            resource_names: List of person resource names

        Returns:
            Set of normalized email addresses

        Note:
            Google People API limits getBatchGet to 50 resources per request.
        """
        emails: Set[str] = set()

        # Process in batches of 50 (API limit)
        PEOPLE_API_BATCH_SIZE = 50
        for i in range(0, len(resource_names), PEOPLE_API_BATCH_SIZE):
            batch = resource_names[i : i + PEOPLE_API_BATCH_SIZE]

            result = self._execute_with_retry(
                self.service.people().getBatchGet(
                    resourceNames=batch,
                    personFields="emailAddresses",
                )
            )

            for person_response in result.get("responses", []):
                person = person_response.get("person", {})
                for email_obj in person.get("emailAddresses", []):
                    email_value = email_obj.get("value", "")
                    if email_value:
                        emails.add(email_value.lower().strip())

        return emails
