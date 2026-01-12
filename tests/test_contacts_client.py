"""Tests for Contacts client."""

from unittest.mock import MagicMock, patch

import pytest

from gmail_cleanup.contacts_client import ContactsClient
from gmail_cleanup.exceptions import ContactGroupNotFoundError


class TestContactsClient:
    """Tests for ContactsClient class."""

    @pytest.fixture
    def contacts_client(self, mock_credentials):
        """Create a ContactsClient with mock credentials."""
        with patch("gmail_cleanup.contacts_client.build") as mock_build:
            mock_service = MagicMock()
            mock_build.return_value = mock_service
            client = ContactsClient(mock_credentials)
            client.service = mock_service
            yield client

    def test_list_contact_groups(self, contacts_client):
        """Test listing contact groups."""
        contacts_client.service.contactGroups().list().execute.return_value = {
            "contactGroups": [
                {
                    "resourceName": "contactGroups/123",
                    "name": "Family",
                    "groupType": "USER_CONTACT_GROUP",
                },
                {
                    "resourceName": "contactGroups/456",
                    "name": "Work",
                    "groupType": "USER_CONTACT_GROUP",
                },
                {
                    "resourceName": "contactGroups/starred",
                    "name": "Starred",
                    "groupType": "SYSTEM_CONTACT_GROUP",
                },
            ]
        }

        groups = contacts_client.list_contact_groups()

        # Should only return user contact groups
        assert len(groups) == 2
        names = {g.name for g in groups}
        assert names == {"Family", "Work"}

    def test_list_contact_groups_cached(self, contacts_client):
        """Test that contact groups are cached."""
        contacts_client.service.contactGroups().list().execute.return_value = {
            "contactGroups": [
                {
                    "resourceName": "contactGroups/123",
                    "name": "Test",
                    "groupType": "USER_CONTACT_GROUP",
                }
            ]
        }

        # First call
        contacts_client.list_contact_groups()
        # Second call should use cache
        contacts_client.list_contact_groups()

        # Should only call API once
        assert (
            contacts_client.service.contactGroups().list().execute.call_count == 1
        )

    def test_get_group_by_name(self, contacts_client):
        """Test getting a group by name."""
        contacts_client.service.contactGroups().list().execute.return_value = {
            "contactGroups": [
                {
                    "resourceName": "contactGroups/123",
                    "name": "keeper",
                    "groupType": "USER_CONTACT_GROUP",
                }
            ]
        }

        group = contacts_client.get_group_by_name("keeper")

        assert group.name == "keeper"
        assert group.resource_name == "contactGroups/123"

    def test_get_group_not_found(self, contacts_client):
        """Test getting a non-existent group raises error."""
        contacts_client.service.contactGroups().list().execute.return_value = {
            "contactGroups": [
                {
                    "resourceName": "contactGroups/123",
                    "name": "other",
                    "groupType": "USER_CONTACT_GROUP",
                }
            ]
        }

        with pytest.raises(ContactGroupNotFoundError) as exc_info:
            contacts_client.get_group_by_name("keeper")

        assert "keeper" in str(exc_info.value)

    def test_get_group_member_emails(self, contacts_client):
        """Test getting member emails from a group."""
        # Setup list groups response
        contacts_client.service.contactGroups().list().execute.return_value = {
            "contactGroups": [
                {
                    "resourceName": "contactGroups/123",
                    "name": "keeper",
                    "groupType": "USER_CONTACT_GROUP",
                }
            ]
        }

        # Setup get group response
        contacts_client.service.contactGroups().get().execute.return_value = {
            "resourceName": "contactGroups/123",
            "name": "keeper",
            "memberResourceNames": ["people/person1", "people/person2"],
        }

        # Setup batch get people response
        contacts_client.service.people().getBatchGet().execute.return_value = {
            "responses": [
                {
                    "person": {
                        "emailAddresses": [
                            {"value": "person1@example.com"},
                            {"value": "person1-alt@example.com"},
                        ]
                    }
                },
                {"person": {"emailAddresses": [{"value": "person2@example.com"}]}},
            ]
        }

        emails = contacts_client.get_group_member_emails("keeper")

        assert emails == {
            "person1@example.com",
            "person1-alt@example.com",
            "person2@example.com",
        }

    def test_get_keeper_emails_multiple_groups(self, contacts_client):
        """Test getting keeper emails from multiple groups."""
        contacts_client.service.contactGroups().list().execute.return_value = {
            "contactGroups": [
                {
                    "resourceName": "contactGroups/1",
                    "name": "group1",
                    "groupType": "USER_CONTACT_GROUP",
                },
                {
                    "resourceName": "contactGroups/2",
                    "name": "group2",
                    "groupType": "USER_CONTACT_GROUP",
                },
            ]
        }

        contacts_client.service.contactGroups().get().execute.side_effect = [
            {"memberResourceNames": ["people/p1"]},
            {"memberResourceNames": ["people/p2"]},
        ]

        contacts_client.service.people().getBatchGet().execute.side_effect = [
            {"responses": [{"person": {"emailAddresses": [{"value": "a@test.com"}]}}]},
            {"responses": [{"person": {"emailAddresses": [{"value": "b@test.com"}]}}]},
        ]

        emails = contacts_client.get_keeper_emails(["group1", "group2"])

        assert emails == {"a@test.com", "b@test.com"}

    def test_get_keeper_emails_cached(self, contacts_client):
        """Test that keeper emails are cached."""
        contacts_client._keeper_emails_cache = {"cached@example.com"}

        emails = contacts_client.get_keeper_emails(["any_group"])

        # Should return cached value without API calls
        assert emails == {"cached@example.com"}
        contacts_client.service.contactGroups().list().execute.assert_not_called()

    def test_get_group_by_name_case_insensitive(self, contacts_client):
        """Test that group lookup is case-insensitive."""
        contacts_client.service.contactGroups().list().execute.return_value = {
            "contactGroups": [
                {
                    "resourceName": "contactGroups/123",
                    "name": "KEEPER",
                    "groupType": "USER_CONTACT_GROUP",
                }
            ]
        }

        # Should find "KEEPER" when searching for "keeper" (lowercase)
        group = contacts_client.get_group_by_name("keeper")
        assert group.name == "KEEPER"
        assert group.resource_name == "contactGroups/123"

        # Should also work with exact case
        group = contacts_client.get_group_by_name("KEEPER")
        assert group.name == "KEEPER"

        # Should also work with mixed case
        group = contacts_client.get_group_by_name("Keeper")
        assert group.name == "KEEPER"

    def test_get_group_member_emails_case_insensitive(self, contacts_client):
        """Test that member email lookup is case-insensitive for group name."""
        contacts_client.service.contactGroups().list().execute.return_value = {
            "contactGroups": [
                {
                    "resourceName": "contactGroups/123",
                    "name": "KEEPER",
                    "groupType": "USER_CONTACT_GROUP",
                }
            ]
        }

        contacts_client.service.contactGroups().get().execute.return_value = {
            "resourceName": "contactGroups/123",
            "name": "KEEPER",
            "memberResourceNames": ["people/person1"],
        }

        contacts_client.service.people().getBatchGet().execute.return_value = {
            "responses": [
                {"person": {"emailAddresses": [{"value": "test@example.com"}]}}
            ]
        }

        # Should work with lowercase group name
        emails = contacts_client.get_group_member_emails("keeper")
        assert "test@example.com" in emails
