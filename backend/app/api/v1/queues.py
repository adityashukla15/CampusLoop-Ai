"""Provide queues application functionality."""

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.rate_limit import (
    QUEUE_WRITE_POLICY,
    WRITE_POLICY,
    rate_limit_dependency,
)
from app.core.firestore_pagination import InvalidPaginationCursorError
from app.core.security import get_active_campus_user, require_roles
from app.modules.auth.enums import UserRole
from app.modules.queues.schemas import QueueCreate, QueueResponse, QueueUpdate
from app.modules.queues.analytics_schemas import QueueAnalyticsResponse
from app.modules.queues.alert_schemas import QueueAlertEvaluationResponse
from app.modules.queues.insights_schemas import (
    QueueInsightsResponse,
    CampusQueueInsightsResponse,
)
from app.modules.queues.insights_service import (
    get_queue_insights,
    get_campus_queue_insights,
)
from app.modules.queues.reconciliation_schemas import (
    QueueCounterReconciliationRequest,
    QueueCounterReconciliationResponse,
)
from app.modules.queues.reconciliation_service import (
    QueueCounterReconciliationConflictError,
    QueueCounterReconciliationNotFoundError,
    QueueCounterReconciliationPermissionError,
    reconcile_queue_counters,
)
from app.modules.campuses.service import get_campus
from app.modules.queues.service import (
    CampusInactiveError,
    CampusNotFoundError,
    QueueCampusMismatchError,
    QueueNotFoundError,
    create_queue,
    get_queue,
    list_queues,
    set_queue_paused,
    update_queue,
)


from app.modules.queues.entry_schemas import (
    QueueEntryResponse,
    QueueStatusResponse,
)
from app.modules.queues.prediction_service import get_queue_status
from app.modules.queues.analytics_service import get_queue_analytics
from app.modules.queues.alert_service import evaluate_queue_alerts
from app.modules.queues.training import train_wait_time_model
from app.modules.queues.model_registry import save_approved_model
from app.modules.queues.entry_service import (
    DuplicateActiveQueueEntryError,
    QueueCapacityReachedError,
    QueueEntryCampusMismatchError,
    QueueEntryNotFoundError,
    QueueEntryOwnershipError,
    QueueEntryStateError,
    QueueInactiveError,
    QueuePausedError,
    QueueNotFoundError as EntryQueueNotFoundError,
    cancel_queue_entry,
    complete_queue_entry,
    join_queue,
    list_my_active_entries,
    start_serving,
)

router = APIRouter(
    prefix="/queues",
    tags=["Queue Management"],
)
queue_write_rate_limit = rate_limit_dependency(
    QUEUE_WRITE_POLICY,
    get_active_campus_user,
)
write_rate_limit = rate_limit_dependency(
    WRITE_POLICY,
    get_active_campus_user,
)


def get_profile_campus_id(campus_user: dict) -> str:
    """Return profile campus id."""
    campus_id = campus_user["profile"].get("campusId")

    if not campus_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "CAMPUS_NOT_ASSIGNED",
                "message": "Your account is not assigned to a campus.",
            },
        )

    return campus_id


def ensure_queue_access(queue: dict, campus_user: dict) -> None:
    """Ensure queue access."""
    profile = campus_user["profile"]

    if profile.get("role") == UserRole.ADMIN.value:
        return

    campus_id = get_profile_campus_id(campus_user)

    if queue["campus_id"] != campus_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "QUEUE_NOT_FOUND",
                "message": "Queue does not exist.",
            },
        )


@router.post(
    "",
    response_model=QueueResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(write_rate_limit)],
)
def create_new_queue(
    queue_data: QueueCreate,
    campus_id: str | None = Query(default=None),
    campus_user: dict = Depends(require_roles(UserRole.ADMIN, UserRole.STAFF)),
):
    """Create new queue."""
    profile = campus_user["profile"]

    if profile.get("role") == UserRole.ADMIN.value:
        if not campus_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "CAMPUS_ID_REQUIRED",
                    "message": "Admin must provide a campus_id.",
                },
            )
        target_campus_id = campus_id
    else:
        target_campus_id = get_profile_campus_id(campus_user)

    try:
        return create_queue(
            campus_id=target_campus_id,
            queue_data=queue_data.model_dump(),
        )

    except CampusNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "CAMPUS_NOT_FOUND",
                "message": "Campus does not exist.",
            },
        ) from exc

    except CampusInactiveError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CAMPUS_INACTIVE",
                "message": "Cannot create a queue for an inactive campus.",
            },
        ) from exc


@router.get(
    "",
    response_model=list[QueueResponse],
)
def get_all_queues(
    active_only: bool = Query(default=True),
    limit: int = Query(default=50, ge=1, le=100),
    start_after: str | None = Query(default=None, min_length=1, max_length=1500),
    campus_user: dict = Depends(get_active_campus_user),
):
    """Return all queues."""
    profile = campus_user["profile"]
    is_admin = profile.get("role") == UserRole.ADMIN.value

    campus_id = None if is_admin else get_profile_campus_id(campus_user)

    try:
        list_options = {
            "campus_id": campus_id,
            "active_only": active_only if is_admin else True,
            "limit": limit,
        }
        if start_after is not None:
            list_options["start_after"] = start_after
        return list_queues(
            **list_options,
        )
    except InvalidPaginationCursorError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PAGINATION_CURSOR", "message": str(exc)},
        ) from exc


@router.post(
    "/{queue_id}/reconcile-counters",
    response_model=QueueCounterReconciliationResponse,
    dependencies=[Depends(write_rate_limit)],
)
def reconcile_existing_queue_counters(
    queue_id: str,
    payload: QueueCounterReconciliationRequest,
    campus_user: dict = Depends(require_roles(UserRole.ADMIN)),
):
    """Perform the reconcile existing queue counters operation."""
    try:
        return reconcile_queue_counters(
            queue_id,
            campus_user,
            apply=payload.apply,
        )
    except QueueCounterReconciliationNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "QUEUE_NOT_FOUND", "message": str(exc)},
        ) from exc
    except QueueCounterReconciliationPermissionError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "QUEUE_RECONCILIATION_FORBIDDEN", "message": str(exc)},
        ) from exc
    except QueueCounterReconciliationConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "QUEUE_COUNTERS_CHANGED",
                "message": str(exc),
            },
        ) from exc


@router.post(
    "/{queue_id}/entries",
    response_model=QueueEntryResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(queue_write_rate_limit)],
)
def join_queue_entry(
    queue_id: str,
    campus_user: dict = Depends(require_roles(UserRole.STUDENT)),
):
    """Perform the join queue entry operation."""
    student_campus_id = get_profile_campus_id(campus_user)

    try:
        return join_queue(
            queue_id=queue_id,
            student_uid=campus_user["firebase_user"]["uid"],
            student_campus_id=student_campus_id,
        )
    except EntryQueueNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "QUEUE_NOT_FOUND", "message": "Queue does not exist."},
        ) from exc
    except QueueInactiveError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "QUEUE_INACTIVE", "message": "This queue is not active."},
        ) from exc
    except QueuePausedError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "QUEUE_PAUSED", "message": "This queue is paused."},
        ) from exc
    except DuplicateActiveQueueEntryError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "DUPLICATE_ACTIVE_ENTRY",
                "message": "You already have an active entry in this queue.",
            },
        ) from exc
    except QueueCapacityReachedError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "QUEUE_CAPACITY_REACHED",
                "message": "This queue has reached capacity.",
            },
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "CAMPUS_MISMATCH",
                "message": "This queue belongs to another campus.",
            },
        ) from exc


@router.get(
    "/my-entries",
    response_model=list[QueueEntryResponse],
)
def get_my_queue_entries(
    limit: int = Query(default=50, ge=1, le=100),
    start_after: str | None = Query(default=None, min_length=1, max_length=1500),
    campus_user: dict = Depends(require_roles(UserRole.STUDENT)),
):
    """Return my queue entries."""
    try:
        if limit == 50 and start_after is None:
            return list_my_active_entries(
                student_uid=campus_user["firebase_user"]["uid"],
            )
        return list_my_active_entries(
            student_uid=campus_user["firebase_user"]["uid"],
            limit=limit,
            start_after=start_after,
        )
    except InvalidPaginationCursorError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PAGINATION_CURSOR", "message": str(exc)},
        ) from exc


@router.patch(
    "/entries/{entry_id}/cancel",
    response_model=QueueEntryResponse,
    dependencies=[Depends(queue_write_rate_limit)],
)
def cancel_my_queue_entry(
    entry_id: str,
    campus_user: dict = Depends(require_roles(UserRole.STUDENT)),
):
    """Perform the cancel my queue entry operation."""
    try:
        return cancel_queue_entry(
            entry_id=entry_id,
            student_uid=campus_user["firebase_user"]["uid"],
        )
    except QueueEntryNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "ENTRY_NOT_FOUND",
                "message": "Queue entry does not exist.",
            },
        ) from exc
    except QueueEntryOwnershipError as exc:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "ENTRY_NOT_OWNED",
                "message": "You cannot cancel another student's entry.",
            },
        ) from exc
    except QueueEntryStateError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "INVALID_ENTRY_STATE",
                "message": "Only waiting entries can be cancelled.",
            },
        ) from exc


@router.patch(
    "/entries/{entry_id}/serve",
    response_model=QueueEntryResponse,
    dependencies=[Depends(queue_write_rate_limit)],
)
def serve_queue_entry(
    entry_id: str,
    campus_user: dict = Depends(require_roles(UserRole.STAFF, UserRole.ADMIN)),
):
    """Perform the serve queue entry operation."""
    profile = campus_user["profile"]
    is_admin = profile.get("role") == UserRole.ADMIN.value
    campus_id = None if is_admin else get_profile_campus_id(campus_user)

    try:
        return start_serving(
            entry_id=entry_id,
            campus_id=campus_id,
        )
    except (QueueEntryNotFoundError, QueueNotFoundError) as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "ENTRY_NOT_FOUND",
                "message": "Queue entry or its queue does not exist.",
            },
        ) from exc
    except QueueEntryCampusMismatchError as exc:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "CAMPUS_MISMATCH",
                "message": "This entry belongs to another campus.",
            },
        ) from exc
    except QueueEntryStateError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "INVALID_ENTRY_STATE",
                "message": "Only waiting entries can be served.",
            },
        ) from exc


@router.patch(
    "/entries/{entry_id}/complete",
    response_model=QueueEntryResponse,
    dependencies=[Depends(queue_write_rate_limit)],
)
def complete_serving_entry(
    entry_id: str,
    campus_user: dict = Depends(require_roles(UserRole.STAFF, UserRole.ADMIN)),
):
    """Perform the complete serving entry operation."""
    profile = campus_user["profile"]
    is_admin = profile.get("role") == UserRole.ADMIN.value
    campus_id = None if is_admin else get_profile_campus_id(campus_user)

    try:
        return complete_queue_entry(
            entry_id=entry_id,
            campus_id=campus_id,
        )
    except (QueueEntryNotFoundError, QueueNotFoundError) as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "ENTRY_NOT_FOUND",
                "message": "Queue entry or its queue does not exist.",
            },
        ) from exc
    except QueueEntryCampusMismatchError as exc:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "CAMPUS_MISMATCH",
                "message": "This entry belongs to another campus.",
            },
        ) from exc
    except QueueEntryStateError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "INVALID_ENTRY_STATE",
                "message": "Only serving entries can be completed.",
            },
        ) from exc


@router.get(
    "/{queue_id}/analytics",
    response_model=QueueAnalyticsResponse,
)
def get_queue_analytics_endpoint(
    queue_id: str,
    days: int = Query(default=7, ge=1, le=90),
    campus_user: dict = Depends(get_active_campus_user),
):
    """Return queue analytics endpoint."""
    profile = campus_user["profile"]
    is_admin = profile.get("role") == UserRole.ADMIN.value

    campus_id = None if is_admin else get_profile_campus_id(campus_user)

    try:
        return get_queue_analytics(
            queue_id=queue_id,
            campus_id=campus_id,
            days=days,
        )

    except (QueueNotFoundError, QueueCampusMismatchError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "QUEUE_NOT_FOUND",
                "message": "Queue does not exist.",
            },
        ) from exc


@router.get(
    "/{queue_id}/status",
    response_model=QueueStatusResponse,
)
def get_queue_status_endpoint(
    queue_id: str,
    campus_user: dict = Depends(get_active_campus_user),
):
    """Return queue status endpoint."""
    profile = campus_user["profile"]
    is_admin = profile.get("role") == UserRole.ADMIN.value

    campus_id = None if is_admin else get_profile_campus_id(campus_user)

    try:
        return get_queue_status(
            queue_id=queue_id,
            campus_id=campus_id,
        )

    except QueueNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "QUEUE_NOT_FOUND",
                "message": "Queue does not exist.",
            },
        ) from exc

    except QueueCampusMismatchError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "QUEUE_NOT_FOUND",
                "message": "Queue does not exist.",
            },
        ) from exc


@router.post(
    "/{queue_id}/train-model",
    dependencies=[Depends(write_rate_limit)],
)
def train_queue_model(
    queue_id: str,
    _campus_user: dict = Depends(require_roles(UserRole.ADMIN)),
):
    """Perform the train queue model operation."""
    queue = get_queue(queue_id)

    if queue is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "QUEUE_NOT_FOUND",
                "message": "Queue does not exist.",
            },
        )

    result = train_wait_time_model(queue_id)
    artifact_saved = False

    if result["status"] == "approved":
        save_approved_model(result)
        artifact_saved = True

    response = {key: value for key, value in result.items() if key != "model"}
    response["artifact_saved"] = artifact_saved

    return response


@router.get(
    "/insights/campus",
    response_model=CampusQueueInsightsResponse,
)
def get_campus_queue_insights_endpoint(
    days: int = Query(default=7, ge=1, le=90),
    campus_id: str | None = Query(default=None, min_length=1),
    campus_user: dict = Depends(get_active_campus_user),
):
    """Return campus queue insights endpoint."""
    profile = campus_user["profile"]
    is_admin = profile.get("role") == UserRole.ADMIN.value

    if is_admin:
        if not campus_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "CAMPUS_ID_REQUIRED",
                    "message": "Admin must provide a campus ID.",
                },
            )
        target_campus_id = campus_id
    else:
        target_campus_id = get_profile_campus_id(campus_user)

        if campus_id is not None and campus_id != target_campus_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "code": "CAMPUS_NOT_FOUND",
                    "message": "Campus does not exist.",
                },
            )

    if get_campus(target_campus_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "CAMPUS_NOT_FOUND",
                "message": "Campus does not exist.",
            },
        )

    return get_campus_queue_insights(
        campus_id=target_campus_id,
        days=days,
    )


@router.get(
    "/{queue_id}/insights",
    response_model=QueueInsightsResponse,
)
def get_queue_insights_endpoint(
    queue_id: str,
    days: int = Query(default=7, ge=1, le=90),
    campus_user: dict = Depends(get_active_campus_user),
):
    """Return queue insights endpoint."""
    profile = campus_user["profile"]
    is_admin = profile.get("role") == UserRole.ADMIN.value

    campus_id = None if is_admin else get_profile_campus_id(campus_user)

    try:
        return get_queue_insights(
            queue_id=queue_id,
            campus_id=campus_id,
            days=days,
        )
    except (QueueNotFoundError, QueueCampusMismatchError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "QUEUE_NOT_FOUND",
                "message": "Queue does not exist.",
            },
        ) from exc


@router.get(
    "/{queue_id}",
    response_model=QueueResponse,
)
def get_queue_by_id(
    queue_id: str,
    campus_user: dict = Depends(get_active_campus_user),
):
    """Return queue by id."""
    queue = get_queue(queue_id)

    if queue is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "QUEUE_NOT_FOUND",
                "message": "Queue does not exist.",
            },
        )

    ensure_queue_access(queue, campus_user)

    return queue


@router.patch(
    "/{queue_id}",
    response_model=QueueResponse,
    dependencies=[Depends(queue_write_rate_limit)],
)
def update_existing_queue(
    queue_id: str,
    queue_data: QueueUpdate,
    campus_user: dict = Depends(require_roles(UserRole.ADMIN, UserRole.STAFF)),
):
    """Update existing queue."""
    profile = campus_user["profile"]
    is_admin = profile.get("role") == UserRole.ADMIN.value

    campus_id = None if is_admin else get_profile_campus_id(campus_user)

    try:
        return update_queue(
            queue_id=queue_id,
            update_data=queue_data.model_dump(exclude_unset=True),
            campus_id=campus_id,
        )

    except QueueNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "QUEUE_NOT_FOUND",
                "message": "Queue does not exist.",
            },
        ) from exc

    except QueueCampusMismatchError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "QUEUE_NOT_FOUND",
                "message": "Queue does not exist.",
            },
        ) from exc


@router.patch(
    "/{queue_id}/pause",
    response_model=QueueResponse,
    dependencies=[Depends(queue_write_rate_limit)],
)
def pause_or_resume_queue(
    queue_id: str,
    is_paused: bool = Query(...),
    campus_user: dict = Depends(require_roles(UserRole.ADMIN, UserRole.STAFF)),
):
    """Perform the pause or resume queue operation."""
    profile = campus_user["profile"]
    is_admin = profile.get("role") == UserRole.ADMIN.value

    campus_id = None if is_admin else get_profile_campus_id(campus_user)

    try:
        return set_queue_paused(
            queue_id=queue_id,
            is_paused=is_paused,
            campus_id=campus_id,
        )

    except QueueNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "QUEUE_NOT_FOUND",
                "message": "Queue does not exist.",
            },
        ) from exc

    except QueueCampusMismatchError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "QUEUE_NOT_FOUND",
                "message": "Queue does not exist.",
            },
        ) from exc


@router.post(
    "/{queue_id}/alerts/evaluate",
    response_model=QueueAlertEvaluationResponse,
    dependencies=[Depends(write_rate_limit)],
)
def evaluate_queue_alerts_endpoint(
    queue_id: str,
    delay_threshold_minutes: int = Query(default=30, ge=1, le=240),
    overload_threshold_percent: int = Query(default=80, ge=1, le=100),
    campus_user: dict = Depends(require_roles(UserRole.ADMIN, UserRole.STAFF)),
):
    """Perform the evaluate queue alerts endpoint operation."""
    profile = campus_user["profile"]
    is_admin = profile.get("role") == UserRole.ADMIN.value

    campus_id = None if is_admin else get_profile_campus_id(campus_user)

    queue = get_queue(queue_id)

    if queue is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "QUEUE_NOT_FOUND",
                "message": "Queue does not exist.",
            },
        )

    ensure_queue_access(queue, campus_user)

    try:
        return evaluate_queue_alerts(
            queue_id=queue_id,
            campus_id=campus_id,
            delay_threshold_minutes=delay_threshold_minutes,
            overload_threshold_percent=overload_threshold_percent,
        )
    except (ValueError, PermissionError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "QUEUE_NOT_FOUND",
                "message": "Queue does not exist.",
            },
        ) from exc
