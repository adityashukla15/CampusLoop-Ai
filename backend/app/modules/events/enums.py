from enum import Enum


class EventStatus(str, Enum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    CANCELLED = "CANCELLED"
    COMPLETED = "COMPLETED"


class EventCategory(str, Enum):
    ACADEMIC = "ACADEMIC"
    WORKSHOP = "WORKSHOP"
    HACKATHON = "HACKATHON"
    CULTURAL = "CULTURAL"
    SPORTS = "SPORTS"
    SEMINAR = "SEMINAR"
    OTHER = "OTHER"
