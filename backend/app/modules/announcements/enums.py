"""Provide enums application functionality."""

from enum import Enum


class AudienceRole(str, Enum):
    """Represent AudienceRole data and behavior."""

    STUDENT = "STUDENT"
    FACULTY = "FACULTY"
    STAFF = "STAFF"
    ADMIN = "ADMIN"


class AnnouncementPriority(str, Enum):
    """Represent AnnouncementPriority data and behavior."""

    LOW = "LOW"
    NORMAL = "NORMAL"
    HIGH = "HIGH"
    URGENT = "URGENT"


class AnnouncementStatus(str, Enum):
    """Represent AnnouncementStatus data and behavior."""

    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    ARCHIVED = "ARCHIVED"


class AnnouncementCategory(str, Enum):
    """Represent AnnouncementCategory data and behavior."""

    GENERAL = "GENERAL"
    ACADEMIC = "ACADEMIC"
    EXAMINATION = "EXAMINATION"
    PLACEMENT = "PLACEMENT"
    HOLIDAY = "HOLIDAY"
    EMERGENCY = "EMERGENCY"
    OTHER = "OTHER"
    EXAM = "EXAM"
    EVENT = "EVENT"
    SAFETY = "SAFETY"
    MAINTENANCE = "MAINTENANCE"
