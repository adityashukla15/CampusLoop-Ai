"""Define queue enums shared by persistence and API schemas."""

from enum import Enum


class QueueEntryStatus(str, Enum):
    """Represent the lifecycle states of a queue entry."""

    WAITING = "WAITING"
    SERVING = "SERVING"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class PredictionSource(str, Enum):
    """Represent the source of a queue wait-time estimate."""

    ML = "ml"
    FALLBACK = "fallback"
