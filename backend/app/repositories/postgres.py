"""Provide postgres application functionality."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campus import Campus
from app.models.content import Event
from app.models.queues import Queue
from app.repositories.base import BaseRepository


class CampusRepository(BaseRepository[Campus]):
    """Represent CampusRepository data and behavior."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Campus)

    async def get_by_code(self, code: str) -> Campus | None:
        """Return by code."""
        statement = select(Campus).where(Campus.code == code)
        return (await self.session.execute(statement)).scalar_one_or_none()


class QueueRepository(BaseRepository[Queue]):
    """Represent QueueRepository data and behavior."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Queue)


class EventRepository(BaseRepository[Event]):
    """Represent EventRepository data and behavior."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Event)
