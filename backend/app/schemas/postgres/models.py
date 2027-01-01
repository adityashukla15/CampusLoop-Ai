"""Provide models application functionality."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class PostgresRecord(BaseModel):
    """Represent PostgresRecord data and behavior."""

    model_config = ConfigDict(from_attributes=True)


class IdentityRecord(PostgresRecord):
    """Represent IdentityRecord data and behavior."""

    id: UUID
    created_at: datetime
    updated_at: datetime
