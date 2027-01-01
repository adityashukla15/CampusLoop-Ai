"""Provide postgres service application functionality."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campus import Campus, CampusAssignment
from app.models.identity import User
from app.repositories.campuses import CampusRepository


class CampusNotFoundError(Exception):
    """Represent CampusNotFoundError data and behavior."""

    pass


class CampusCodeAlreadyExistsError(Exception):
    """Represent CampusCodeAlreadyExistsError data and behavior."""

    pass


class UserNotFoundError(Exception):
    """Represent UserNotFoundError data and behavior."""

    pass


class CampusInactiveError(Exception):
    """Represent CampusInactiveError data and behavior."""

    pass


class CampusScopeError(Exception):
    """Represent CampusScopeError data and behavior."""

    pass


class SelfCampusAssignmentError(Exception):
    """Represent SelfCampusAssignmentError data and behavior."""

    pass


def serialize_campus(campus: Campus) -> dict:
    """Perform the serialize campus operation."""
    return {
        "id": str(campus.id),
        "name": campus.name,
        "code": campus.code,
        "description": campus.description,
        "address": {
            "address_line1": campus.address_line1,
            "address_line2": campus.address_line2,
            "city": campus.city,
            "state": campus.state,
            "postal_code": campus.postal_code,
            "country": campus.country,
        },
        "contact_email": campus.contact_email,
        "contact_phone": campus.contact_phone,
        "is_active": campus.is_active,
        "created_at": campus.created_at,
        "updated_at": campus.updated_at,
    }


def serialize_admin_user(user: User) -> dict:
    """Perform the serialize admin user operation."""
    return {
        "uid": str(user.id),
        "email": user.email,
        "display_name": user.display_name,
        "role": user.role.value,
        "status": user.status.value,
        "campus_id": str(user.campus_id) if user.campus_id else None,
        "campus_name": user.campus.name if user.campus else None,
        "department": user.department,
        "year": user.year,
        "created_at": user.created_at,
        "updated_at": user.updated_at,
    }


class PostgresCampusService:
    """Represent PostgresCampusService data and behavior."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repository = CampusRepository(session)

    async def create(self, values: dict) -> dict:
        """Create the requested value."""
        if await self.repository.get_by_code(values["code"]):
            raise CampusCodeAlreadyExistsError
        try:
            campus = await self.repository.create(values)
        except IntegrityError as exc:
            raise CampusCodeAlreadyExistsError from exc
        return serialize_campus(campus)

    async def get(self, campus_id: str, *, actor: User, is_admin: bool) -> dict:
        """Return the requested value."""
        parsed_id = self._parse_campus_id(campus_id)
        campus = await self.repository.get(parsed_id)
        if campus is None:
            raise CampusNotFoundError
        if not is_admin:
            if not campus.is_active or actor.campus_id != campus.id:
                raise CampusNotFoundError
        return serialize_campus(campus)

    async def list(
        self,
        *,
        actor: User,
        is_admin: bool,
        active_only: bool,
        limit: int,
        start_after: str | None,
    ) -> list[dict]:
        """List the requested value."""
        cursor = self._parse_campus_id(start_after) if start_after else None
        assigned_campus_id = None if is_admin else actor.campus_id
        if not is_admin:
            active_only = True
            if assigned_campus_id is None:
                return []
        campuses = await self.repository.list(
            active_only=active_only,
            limit=limit,
            start_after=cursor,
            assigned_campus_id=assigned_campus_id,
        )
        return [serialize_campus(campus) for campus in campuses]

    async def update(self, campus_id: str, updates: dict) -> dict:
        """Update the requested value."""
        if not updates:
            raise ValueError("At least one campus field must be provided.")
        parsed_id = self._parse_campus_id(campus_id)
        campus = await self.repository.get(parsed_id, for_update=True)
        if campus is None:
            raise CampusNotFoundError
        new_code = updates.get("code")
        if new_code and new_code != campus.code:
            existing = await self.repository.get_by_code(new_code)
            if existing is not None:
                raise CampusCodeAlreadyExistsError
        try:
            updated = await self.repository.update(campus, dict(updates))
        except IntegrityError as exc:
            raise CampusCodeAlreadyExistsError from exc
        return serialize_campus(updated)

    async def list_users(
        self,
        *,
        limit: int = 50,
        role: str | None = None,
        status: str | None = None,
        search: str | None = None,
        unassigned: bool = False,
    ) -> list[dict]:
        """List users."""
        users = await self.repository.list_users(
            limit=limit,
            role=role,
            status=status,
            search=search,
            unassigned=unassigned,
        )
        return [serialize_admin_user(user) for user in users]

    async def get_user(self, target_id: str) -> dict:
        """Return user."""
        target = await self.repository.get_user(target_id)
        if target is None:
            raise UserNotFoundError
        return serialize_admin_user(target)

    async def assign(
        self,
        *,
        campus_id: str,
        target_id: str,
        actor: User,
    ) -> dict:
        """Perform the assign operation."""
        parsed_campus_id = self._parse_campus_id(campus_id)
        campus = await self.repository.get(parsed_campus_id, for_update=True)
        if campus is None:
            raise CampusNotFoundError
        if not campus.is_active:
            raise CampusInactiveError
        target = await self.repository.lock_user(target_id)
        if target is None:
            raise UserNotFoundError
        if target.id == actor.id:
            raise SelfCampusAssignmentError
        if target.campus_id != campus.id:
            await self.repository.assign(user=target, campus=campus, actor=actor)
        return {
            "uid": str(target.id),
            "campus_id": str(campus.id),
            "campus_name": campus.name,
        }

    async def update_user(self, target_id: str, updates: dict) -> dict:
        """Update user."""
        target = await self.repository.lock_user(target_id)
        if target is None:
            raise UserNotFoundError
        try:
            updated = await self.repository.update_user(
                target,
                role=updates.get("role"),
                status=updates.get("status"),
            )
        except ValueError as exc:
            raise ValueError("Role or status is invalid.") from exc
        return serialize_admin_user(updated)

    async def assignment_history(self, target_id: str, *, actor: User) -> list[dict]:
        """Perform the assignment history operation."""
        target = await self.repository.get_user(target_id)
        if target is None:
            raise UserNotFoundError
        if target.id != actor.id and actor.role.value != "ADMIN":
            raise CampusScopeError
        assignments: list[CampusAssignment] = await self.repository.assignment_history(
            target.id
        )
        return [
            {
                "uid": str(target.id),
                "campus_id": str(item.campus_id),
                "previous_campus_id": str(item.previous_campus_id)
                if item.previous_campus_id
                else None,
                "actor_uid": str(item.actor_user_id) if item.actor_user_id else None,
                "assigned_at": item.created_at,
            }
            for item in assignments
        ]

    @staticmethod
    def _parse_campus_id(campus_id: str | None) -> UUID:
        """Parse campus id."""
        try:
            return UUID(str(campus_id))
        except (ValueError, TypeError, AttributeError) as exc:
            raise CampusNotFoundError from exc
