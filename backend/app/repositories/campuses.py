"""Provide campuses application functionality."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.campus import Campus, CampusAssignment
from app.models.identity import User, UserRole, UserStatus


class CampusRepository:
    """Represent CampusRepository data and behavior."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, campus_id: UUID, *, for_update: bool = False) -> Campus | None:
        """Return the requested value."""
        statement = select(Campus).where(Campus.id == campus_id)
        if for_update:
            statement = statement.with_for_update()
        return (await self.session.execute(statement)).scalar_one_or_none()

    async def get_by_code(self, code: str) -> Campus | None:
        """Return by code."""
        statement = select(Campus).where(Campus.code == code)
        return (await self.session.execute(statement)).scalar_one_or_none()

    async def list(
        self,
        *,
        active_only: bool,
        limit: int,
        start_after: UUID | None = None,
        assigned_campus_id: UUID | None = None,
    ) -> Sequence[Campus]:
        """List the requested value."""
        statement = select(Campus).order_by(Campus.id)
        if active_only:
            statement = statement.where(Campus.is_active.is_(True))
        if assigned_campus_id is not None:
            statement = statement.where(Campus.id == assigned_campus_id)
        if start_after is not None:
            statement = statement.where(Campus.id > start_after)
        statement = statement.limit(limit)
        return (await self.session.execute(statement)).scalars().all()

    async def create(self, values: dict) -> Campus:
        """Create the requested value."""
        address = values["address"]
        campus = Campus(
            name=values["name"],
            code=values["code"],
            description=values.get("description"),
            address_line1=address["address_line1"],
            address_line2=address.get("address_line2"),
            city=address["city"],
            state=address["state"],
            postal_code=address["postal_code"],
            country=address["country"],
            contact_email=values.get("contact_email"),
            contact_phone=values.get("contact_phone"),
            is_active=True,
        )
        self.session.add(campus)
        await self.session.flush()
        return campus

    async def update(self, campus: Campus, values: dict) -> Campus:
        """Update the requested value."""
        address = values.pop("address", None)
        for key, value in values.items():
            setattr(campus, key, value)
        if address is not None:
            for key, value in address.items():
                setattr(campus, key, value)
        await self.session.flush()
        return campus

    async def list_users(
        self,
        *,
        limit: int,
        search: str | None = None,
        role: str | None = None,
        status: str | None = None,
        unassigned: bool = False,
    ) -> Sequence[User]:
        """List users."""
        statement = (
            select(User)
            .options(selectinload(User.campus))
            .order_by(User.created_at.desc(), User.id)
        )
        if role:
            statement = statement.where(User.role == role)
        if status:
            statement = statement.where(User.status == status)
        if unassigned:
            statement = statement.where(User.campus_id.is_(None))
        if search:
            pattern = f"%{search.strip()}%"
            statement = statement.where(
                or_(
                    User.email.ilike(pattern),
                    User.display_name.ilike(pattern),
                    User.department.ilike(pattern),
                    User.legacy_firebase_uid.ilike(pattern),
                )
            )
        return (await self.session.execute(statement.limit(limit))).scalars().all()

    async def get_user(
        self, identifier: str, *, for_update: bool = False
    ) -> User | None:
        """Return user."""
        try:
            user_id = UUID(identifier)
        except (TypeError, ValueError):
            statement = (
                select(User)
                .options(selectinload(User.campus))
                .where(User.legacy_firebase_uid == identifier)
            )
        else:
            statement = (
                select(User)
                .options(selectinload(User.campus))
                .where(User.id == user_id)
            )
        if for_update:
            statement = statement.with_for_update()
        return (await self.session.execute(statement)).scalar_one_or_none()

    async def lock_user(self, identifier: str) -> User | None:
        """Perform the lock user operation."""
        return await self.get_user(identifier, for_update=True)

    async def assign(
        self,
        *,
        user: User,
        campus: Campus,
        actor: User,
    ) -> CampusAssignment:
        """Perform the assign operation."""
        assignment = CampusAssignment(
            user_id=user.id,
            campus_id=campus.id,
            actor_user_id=actor.id,
            previous_campus_id=user.campus_id,
        )
        user.campus_id = campus.id
        self.session.add(assignment)
        await self.session.flush()
        return assignment

    async def update_user(
        self, user: User, *, role: str | None, status: str | None
    ) -> User:
        """Update user."""
        if role is not None:
            user.role = UserRole(role)
        if status is not None:
            user.status = UserStatus(status)
        await self.session.flush()
        return user

    async def assignment_history(self, user_id: UUID) -> Sequence[CampusAssignment]:
        """Perform the assignment history operation."""
        statement = (
            select(CampusAssignment)
            .where(CampusAssignment.user_id == user_id)
            .order_by(CampusAssignment.created_at.desc(), CampusAssignment.id.desc())
        )
        return (await self.session.execute(statement)).scalars().all()
