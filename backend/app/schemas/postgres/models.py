from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class PostgresRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class IdentityRecord(PostgresRecord):
    id: UUID
    created_at: datetime
    updated_at: datetime
