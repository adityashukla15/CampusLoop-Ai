from enum import Enum


class AudienceRole(str, Enum):
    STUDENT = "STUDENT"
    FACULTY = "FACULTY"
    STAFF = "STAFF"
    ADMIN = "ADMIN"


class AnnouncementPriority(str, Enum):
    LOW = "LOW"
    NORMAL = "NORMAL"
    HIGH = "HIGH"
    URGENT = "URGENT"


class AnnouncementStatus(str, Enum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    ARCHIVED = "ARCHIVED"


class AnnouncementCategory(str, Enum):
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
