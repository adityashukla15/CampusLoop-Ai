"""Provide enums application functionality."""

from enum import Enum


class EventStatus(str, Enum):
    """Represent EventStatus data and behavior."""

    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    CANCELLED = "CANCELLED"
    COMPLETED = "COMPLETED"


class EventCategory(str, Enum):
    """Represent EventCategory data and behavior."""

    ACADEMIC = "ACADEMIC"
    WORKSHOP = "WORKSHOP"
    HACKATHON = "HACKATHON"
    CULTURAL = "CULTURAL"
    SPORTS = "SPORTS"
    SEMINAR = "SEMINAR"
    OTHER = "OTHER"
