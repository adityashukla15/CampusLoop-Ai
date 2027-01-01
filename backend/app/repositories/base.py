"""Provide base application functionality."""

from collections.abc import Sequence
from typing import Generic, TypeVar
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.base import Base


ModelT = TypeVar("ModelT", bound=Base)


class BaseRepository(Generic[ModelT]):
    """Small async repository base for future PostgreSQL feature services."""

    def __init__(self, session: AsyncSession, model: type[ModelT]) -> None:
        self.session = session
        self.model = model

    async def get(self, record_id: UUID) -> ModelT | None:
        """Return the requested value."""
        return await self.session.get(self.model, record_id)

    async def list(self, limit: int = 100) -> Sequence[ModelT]:
        """List the requested value."""
        limit = min(max(limit, 1), 500)
        statement = select(self.model).limit(limit)
        result = await self.session.execute(statement)
        return result.scalars().all()

    async def add(self, record: ModelT) -> ModelT:
        """Add the requested value."""
        self.session.add(record)
        await self.session.flush()
        return record
