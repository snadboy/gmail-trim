"""Data models for gmail-auto-cleanup."""

import re
from datetime import datetime
from enum import Enum
from typing import Dict, Optional, Set, List

from pydantic import BaseModel, Field, computed_field


class ThreadStatus(str, Enum):
    """Status of a thread during cleanup processing."""

    PENDING = "pending"
    PRESERVED_BY_LABEL = "preserved_by_label"
    PRESERVED_BY_LABEL_DAYS = "preserved_by_label_days"
    PRESERVED_BY_CONTACT = "preserved_by_contact"
    DELETED = "deleted"
    ERROR = "error"


class AddressLocation(str, Enum):
    """Location where an email address was found."""

    FROM = "from"
    TO = "to"
    CC = "cc"
    BCC = "bcc"


class EmailAddress(BaseModel):
    """Represents an email address extracted from a message."""

    address: str
    name: Optional[str] = None

    @computed_field
    @property
    def normalized(self) -> str:
        """Lowercase, stripped email for comparison."""
        return self.address.lower().strip()


class ThreadAddresses(BaseModel):
    """Addresses organized by location in a thread."""

    from_addresses: Set[str] = Field(default_factory=set)
    to_addresses: Set[str] = Field(default_factory=set)
    cc_addresses: Set[str] = Field(default_factory=set)
    bcc_addresses: Set[str] = Field(default_factory=set)

    model_config = {"arbitrary_types_allowed": True}

    @property
    def all_addresses(self) -> Set[str]:
        """Get all addresses from all locations."""
        return (
            self.from_addresses
            | self.to_addresses
            | self.cc_addresses
            | self.bcc_addresses
        )

    def find_address_locations(self, address: str) -> List[AddressLocation]:
        """Find which locations contain this address."""
        locations = []
        addr_lower = address.lower()
        if addr_lower in self.from_addresses:
            locations.append(AddressLocation.FROM)
        if addr_lower in self.to_addresses:
            locations.append(AddressLocation.TO)
        if addr_lower in self.cc_addresses:
            locations.append(AddressLocation.CC)
        if addr_lower in self.bcc_addresses:
            locations.append(AddressLocation.BCC)
        return locations


# Regex pattern for KEEP retention labels
# Only accepts: KEEP_nD (days), KEEP_nW (weeks), KEEP_nM (months)
# Requires underscore and time unit suffix
KEEP_DAYS_PATTERN = re.compile(
    r"^KEEP_(\d{1,3})(D|W|M)$",
    re.IGNORECASE
)

# Pattern to detect any KEEP-like label (for logging unrecognized ones)
KEEP_LIKE_PATTERN = re.compile(r"^KEEP[_\d]", re.IGNORECASE)

# Multipliers for time unit suffixes
TIME_UNIT_MULTIPLIERS = {
    "d": 1,     # D = days
    "w": 7,     # W = weeks (7 days)
    "m": 30,    # M = months (30 days)
}


def parse_keep_days_label(label_name: str) -> Optional[int]:
    """Parse a KEEP retention label and return the number of days.

    Only accepts strict format: KEEP_nD, KEEP_nW, KEEP_nM
    - KEEP_7D: 7 days
    - KEEP_2W: 2 weeks (14 days)
    - KEEP_3M: 3 months (90 days)

    Args:
        label_name: Label name to parse

    Returns:
        Number of days if valid KEEP retention label, None otherwise
    """
    match = KEEP_DAYS_PATTERN.match(label_name)
    if match:
        value = int(match.group(1))
        unit = match.group(2).lower()

        multiplier = TIME_UNIT_MULTIPLIERS.get(unit, 1)
        days = value * multiplier

        if 1 <= days <= 3650:  # Max ~10 years
            return days
    return None


def is_unrecognized_keep_label(label_name: str) -> bool:
    """Check if a label looks like a KEEP label but isn't recognized.

    Used to log warnings for labels like KEEP60, KEEP_2Y, etc.

    Args:
        label_name: Label name to check

    Returns:
        True if label looks like KEEP* but isn't the main KEEP label
        and isn't a valid retention label
    """
    # Exact "KEEP" is the main label, not unrecognized
    if label_name.upper() == "KEEP":
        return False

    # Check if it looks like a KEEP label
    if not KEEP_LIKE_PATTERN.match(label_name):
        return False

    # If it matches our valid pattern, it's recognized
    if KEEP_DAYS_PATTERN.match(label_name):
        return False

    # Looks like KEEP* but doesn't match valid patterns
    return True


class ThreadInfo(BaseModel):
    """Information about a Gmail thread."""

    id: str
    subject: Optional[str] = None
    snippet: Optional[str] = None
    date: datetime
    labels: List[str] = Field(default_factory=list)
    label_names: List[str] = Field(default_factory=list)  # Human-readable label names
    addresses: ThreadAddresses = Field(default_factory=ThreadAddresses)
    message_count: int = 0
    status: ThreadStatus = ThreadStatus.PENDING
    retention_days: Optional[int] = None  # Days to keep (None = forever, 0 = delete)
    preserved_by_label: Optional[str] = None  # Which label preserved this
    preserved_by_contact: Optional[str] = None  # Which contact email preserved this
    preserved_contact_locations: List[AddressLocation] = Field(default_factory=list)

    model_config = {"arbitrary_types_allowed": True}


class ContactGroup(BaseModel):
    """A Google Contact Group with its members."""

    resource_name: str
    name: str
    member_emails: Set[str] = Field(default_factory=set)

    model_config = {"arbitrary_types_allowed": True}


class ContactLocationStats(BaseModel):
    """Statistics for where keeper contacts were found."""

    from_count: int = 0
    to_count: int = 0
    cc_count: int = 0
    bcc_count: int = 0

    @property
    def total(self) -> int:
        """Total matches (a thread can match multiple locations)."""
        return self.from_count + self.to_count + self.cc_count + self.bcc_count

    def increment(self, location: AddressLocation) -> None:
        """Increment count for a specific address location.

        Args:
            location: The address location to increment
        """
        attr = f"{location.value}_count"
        setattr(self, attr, getattr(self, attr) + 1)


class RunStatistics(BaseModel):
    """Statistics for a cleanup run."""

    started_at: datetime
    completed_at: Optional[datetime] = None
    threads_scanned: int = 0
    threads_skipped_cached: int = 0  # Skipped due to cache hit
    threads_skipped_too_new: int = 0  # Skipped because not old enough
    threads_preserved_by_label: int = 0
    threads_preserved_by_label_days: int = 0  # Preserved by KEEP_nnn
    threads_preserved_by_contact: int = 0
    threads_deleted: int = 0
    threads_errored: int = 0
    dry_run: bool = False
    cache_enabled: bool = False
    contact_location_stats: ContactLocationStats = Field(
        default_factory=ContactLocationStats
    )

    @computed_field
    @property
    def duration_seconds(self) -> Optional[float]:
        """Calculate run duration in seconds."""
        if self.completed_at:
            return (self.completed_at - self.started_at).total_seconds()
        return None

    @computed_field
    @property
    def threads_preserved_total(self) -> int:
        """Total threads preserved by any criteria."""
        return (
            self.threads_preserved_by_label
            + self.threads_preserved_by_label_days
            + self.threads_preserved_by_contact
        )


class WebhookPayload(BaseModel):
    """Payload for completion webhook."""

    status: str  # "success" or "failure"
    statistics: RunStatistics
    error_message: Optional[str] = None
