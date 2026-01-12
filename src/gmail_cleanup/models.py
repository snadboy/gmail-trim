"""Data models for gmail-auto-cleanup."""

from datetime import datetime
from enum import Enum
from typing import Optional, Set, List

from pydantic import BaseModel, Field, computed_field


class ThreadStatus(str, Enum):
    """Status of a thread during cleanup processing."""

    PENDING = "pending"
    PRESERVED_BY_LABEL = "preserved_by_label"
    PRESERVED_BY_CONTACT = "preserved_by_contact"
    DELETED = "deleted"
    ERROR = "error"


class EmailAddress(BaseModel):
    """Represents an email address extracted from a message."""

    address: str
    name: Optional[str] = None

    @computed_field
    @property
    def normalized(self) -> str:
        """Lowercase, stripped email for comparison."""
        return self.address.lower().strip()


class ThreadInfo(BaseModel):
    """Information about a Gmail thread."""

    id: str
    subject: Optional[str] = None
    snippet: Optional[str] = None
    date: datetime
    labels: List[str] = Field(default_factory=list)
    addresses: Set[str] = Field(default_factory=set)
    message_count: int = 0
    status: ThreadStatus = ThreadStatus.PENDING

    model_config = {"arbitrary_types_allowed": True}


class ContactGroup(BaseModel):
    """A Google Contact Group with its members."""

    resource_name: str
    name: str
    member_emails: Set[str] = Field(default_factory=set)

    model_config = {"arbitrary_types_allowed": True}


class RunStatistics(BaseModel):
    """Statistics for a cleanup run."""

    started_at: datetime
    completed_at: Optional[datetime] = None
    threads_scanned: int = 0
    threads_preserved_by_label: int = 0
    threads_preserved_by_contact: int = 0
    threads_deleted: int = 0
    threads_errored: int = 0
    dry_run: bool = False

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
        return self.threads_preserved_by_label + self.threads_preserved_by_contact


class WebhookPayload(BaseModel):
    """Payload for completion webhook."""

    status: str  # "success" or "failure"
    statistics: RunStatistics
    error_message: Optional[str] = None
