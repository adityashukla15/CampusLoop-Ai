"""Provide enums application functionality."""

from enum import Enum


class ReportType(str, Enum):
    """Represent ReportType data and behavior."""

    LOST = "LOST"
    FOUND = "FOUND"


class ReportCategory(str, Enum):
    """Represent ReportCategory data and behavior."""

    ELECTRONICS = "ELECTRONICS"
    CLOTHING = "CLOTHING"
    BOOKS = "BOOKS"
    ACCESSORIES = "ACCESSORIES"
    DOCUMENTS = "DOCUMENTS"
    KEYS = "KEYS"
    BAGS = "BAGS"
    WATER_BOTTLES = "WATER_BOTTLES"
    OTHER = "OTHER"


class ReportStatus(str, Enum):
    """Represent ReportStatus data and behavior."""

    OPEN = "OPEN"
    MATCHED = "MATCHED"
    CLAIM_PENDING = "CLAIM_PENDING"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"


class ClaimStatus(str, Enum):
    """Represent ClaimStatus data and behavior."""

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    DISPUTED = "DISPUTED"
