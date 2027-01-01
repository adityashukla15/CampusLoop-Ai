"""Provide events application functionality."""

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.rate_limit import (
    QUEUE_WRITE_POLICY,
    WRITE_POLICY,
    rate_limit_dependency,
)
from app.core.security import get_active_campus_user, require_roles
from app.modules.auth.enums import UserRole
from app.modules.events.enums import EventStatus
from app.modules.events.schemas import (
    EventAttendeeResponse,
    EventCreate,
    EventRegistrationResponse,
    EventRegistrationStatusResponse,
    EventRegistrationCountReconciliationResponse,
    EventResponse,
    EventUpdate,
)
from app.modules.events.service import (
    DuplicateRegistrationError,
    EventCampusMismatchError,
    EventCampusRequiredError,
    EventCapacityReachedError,
    EventNotFoundError,
    EventPermissionError,
    EventStateError,
    InvalidEventStateError,
    RegistrationClosedError,
    RegistrationNotFoundError,
    cancel_event,
    cancel_event_registration,
    complete_event,
    create_event,
    get_event,
    get_event_registration_status,
    list_event_attendees,
    list_events,
    publish_event,
    reconcile_event_registration_count,
    register_for_event,
    update_event,
)


router = APIRouter(prefix="/events", tags=["Events"])
event_write_rate_limit = rate_limit_dependency(
    WRITE_POLICY,
    get_active_campus_user,
)
registration_rate_limit = rate_limit_dependency(
    QUEUE_WRITE_POLICY,
    get_active_campus_user,
)
MANAGER_DEPENDENCY = require_roles(
    UserRole.ADMIN,
    UserRole.FACULTY,
    UserRole.STAFF,
)


def _not_found(message: str = "Event does not exist.") -> None:
    """Perform the not found operation."""
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={"code": "EVENT_NOT_FOUND", "message": message},
    )


def _map_event_error(exc: Exception, *, hide_campus_mismatch: bool = True):
    """Perform the map event error operation."""
    if isinstance(exc, EventNotFoundError):
        _not_found(str(exc))

    if isinstance(exc, EventCampusMismatchError):
        if hide_campus_mismatch:
            _not_found()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "CAMPUS_MISMATCH",
                "message": "Event belongs to another campus.",
            },
        )

    if isinstance(exc, EventPermissionError):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "EVENT_PERMISSION_DENIED",
                "message": str(exc),
            },
        )

    if isinstance(exc, EventCampusRequiredError):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "CAMPUS_NOT_ASSIGNED",
                "message": str(exc),
            },
        )

    if isinstance(
        exc,
        (
            EventStateError,
            InvalidEventStateError,
            DuplicateRegistrationError,
            EventCapacityReachedError,
            RegistrationClosedError,
        ),
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "EVENT_INVALID_STATE", "message": str(exc)},
        )

    if isinstance(exc, RegistrationNotFoundError):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "REGISTRATION_NOT_FOUND",
                "message": str(exc),
            },
        )

    raise exc


@router.post(
    "",
    response_model=EventResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(event_write_rate_limit)],
)
def create_new_event(
    payload: EventCreate,
    campus_user: dict = Depends(MANAGER_DEPENDENCY),
):
    """Create new event."""
    try:
        return create_event(campus_user, payload)
    except (
        EventPermissionError,
        EventCampusRequiredError,
    ) as exc:
        _map_event_error(exc)


@router.get("", response_model=list[EventResponse])
def get_campus_events(
    limit: int = Query(default=50, ge=1, le=100),
    start_after: str | None = Query(default=None, min_length=1, max_length=1500),
    campus_user: dict = Depends(get_active_campus_user),
):
    """Return campus events."""
    try:
        if start_after is None:
            return list_events(campus_user, limit=limit)
        return list_events(
            campus_user,
            limit=limit,
            start_after=start_after,
        )
    except (
        EventNotFoundError,
        EventPermissionError,
        EventCampusRequiredError,
    ) as exc:
        _map_event_error(exc)


@router.get("/{event_id}", response_model=EventResponse)
def retrieve_event(
    event_id: str,
    campus_user: dict = Depends(get_active_campus_user),
):
    """Perform the retrieve event operation."""
    try:
        event = get_event(event_id, campus_user)
    except (
        EventNotFoundError,
        EventNotFoundError,
        EventCampusMismatchError,
        EventPermissionError,
        EventCampusRequiredError,
    ) as exc:
        _map_event_error(exc, hide_campus_mismatch=True)

    profile = campus_user["profile"]
    role = profile.get("role")
    uid = campus_user["firebase_user"]["uid"]
    is_admin = role == UserRole.ADMIN.value
    if event["status"] == EventStatus.PUBLISHED.value:
        if not is_admin and role not in event["target_roles"]:
            _not_found()
        return event

    if is_admin or event["created_by"] == uid:
        return event
    _not_found()


@router.patch(
    "/{event_id}",
    response_model=EventResponse,
    dependencies=[Depends(event_write_rate_limit)],
)
def update_existing_event(
    event_id: str,
    payload: EventUpdate,
    campus_user: dict = Depends(MANAGER_DEPENDENCY),
):
    """Update existing event."""
    try:
        return update_event(
            event_id,
            campus_user,
            payload.model_dump(exclude_unset=True),
        )
    except (
        EventNotFoundError,
        EventCampusMismatchError,
        EventPermissionError,
        EventStateError,
        EventCampusRequiredError,
    ) as exc:
        _map_event_error(exc)


@router.post(
    "/{event_id}/publish",
    response_model=EventResponse,
    dependencies=[Depends(event_write_rate_limit)],
)
def publish_existing_event(
    event_id: str,
    campus_user: dict = Depends(MANAGER_DEPENDENCY),
):
    """Perform the publish existing event operation."""
    try:
        return publish_event(event_id, campus_user)
    except (
        EventNotFoundError,
        EventCampusMismatchError,
        EventPermissionError,
        EventStateError,
        EventCampusRequiredError,
    ) as exc:
        _map_event_error(exc)


@router.post(
    "/{event_id}/cancel",
    response_model=EventResponse,
    dependencies=[Depends(event_write_rate_limit)],
)
def cancel_existing_event(
    event_id: str,
    campus_user: dict = Depends(MANAGER_DEPENDENCY),
):
    """Perform the cancel existing event operation."""
    try:
        return cancel_event(event_id, campus_user)
    except (
        EventNotFoundError,
        EventCampusMismatchError,
        EventPermissionError,
        EventStateError,
        EventCampusRequiredError,
    ) as exc:
        _map_event_error(exc)


@router.post(
    "/{event_id}/complete",
    response_model=EventResponse,
    dependencies=[Depends(event_write_rate_limit)],
)
def complete_existing_event(
    event_id: str,
    campus_user: dict = Depends(MANAGER_DEPENDENCY),
):
    """Perform the complete existing event operation."""
    try:
        return complete_event(event_id, campus_user)
    except (
        EventNotFoundError,
        EventCampusMismatchError,
        EventPermissionError,
        EventStateError,
        EventCampusRequiredError,
    ) as exc:
        _map_event_error(exc)


@router.post(
    "/{event_id}/reconcile-registration-count",
    response_model=EventRegistrationCountReconciliationResponse,
    dependencies=[Depends(event_write_rate_limit)],
)
def reconcile_existing_event_registration_count(
    event_id: str,
    campus_user: dict = Depends(require_roles(UserRole.ADMIN)),
):
    """Perform the reconcile existing event registration count operation."""
    try:
        return reconcile_event_registration_count(
            event_id,
            campus_user,
        )
    except (
        EventNotFoundError,
        EventCampusMismatchError,
        EventPermissionError,
        EventCampusRequiredError,
    ) as exc:
        _map_event_error(exc)


@router.post(
    "/{event_id}/register",
    response_model=EventRegistrationResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(registration_rate_limit)],
)
def register_current_user(
    event_id: str,
    campus_user: dict = Depends(get_active_campus_user),
):
    """Perform the register current user operation."""
    try:
        return register_for_event(event_id, campus_user)
    except (
        EventNotFoundError,
        EventCampusMismatchError,
        EventPermissionError,
        EventCampusRequiredError,
        DuplicateRegistrationError,
        EventCapacityReachedError,
        RegistrationClosedError,
        InvalidEventStateError,
    ) as exc:
        _map_event_error(exc)


@router.delete(
    "/{event_id}/register",
    response_model=EventRegistrationResponse,
    dependencies=[Depends(registration_rate_limit)],
)
def cancel_current_registration(
    event_id: str,
    campus_user: dict = Depends(get_active_campus_user),
):
    """Perform the cancel current registration operation."""
    try:
        return cancel_event_registration(event_id, campus_user)
    except (
        EventNotFoundError,
        EventCampusMismatchError,
        EventPermissionError,
        EventCampusRequiredError,
        RegistrationNotFoundError,
        RegistrationClosedError,
        InvalidEventStateError,
    ) as exc:
        _map_event_error(exc)


@router.get(
    "/{event_id}/registration",
    response_model=EventRegistrationStatusResponse,
)
def get_current_registration(
    event_id: str,
    campus_user: dict = Depends(get_active_campus_user),
):
    """Return current registration."""
    try:
        return get_event_registration_status(event_id, campus_user)
    except (
        EventNotFoundError,
        EventCampusMismatchError,
        EventPermissionError,
        EventCampusRequiredError,
    ) as exc:
        _map_event_error(exc, hide_campus_mismatch=True)


@router.get(
    "/{event_id}/attendees",
    response_model=list[EventAttendeeResponse],
)
def get_event_attendees(
    event_id: str,
    limit: int = Query(default=50, ge=1, le=100),
    start_after: str | None = Query(default=None, min_length=1, max_length=128),
    campus_user: dict = Depends(MANAGER_DEPENDENCY),
):
    """Return event attendees."""
    try:
        if start_after is None:
            return list_event_attendees(
                event_id,
                campus_user,
                limit=limit,
            )
        return list_event_attendees(
            event_id,
            campus_user,
            limit=limit,
            start_after=start_after,
        )
    except (
        EventNotFoundError,
        EventCampusMismatchError,
        EventPermissionError,
        EventCampusRequiredError,
    ) as exc:
        _map_event_error(exc)
