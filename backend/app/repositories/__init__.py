"""Provide init application functionality."""

from app.repositories.base import BaseRepository
from app.repositories.postgres import CampusRepository, EventRepository, QueueRepository

__all__ = ["BaseRepository", "CampusRepository", "EventRepository", "QueueRepository"]
