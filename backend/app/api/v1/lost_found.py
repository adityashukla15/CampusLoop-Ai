"""Lost-and-found API routes and claim workflows."""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Response, UploadFile

from app.core.firestore_pagination import InvalidPaginationCursorError
from app.core.rate_limit import (
    UPLOAD_POLICY,
    WRITE_POLICY,
    rate_limit_dependency,
)
from app.core.security import get_active_campus_user
from app.modules.auth.enums import UserRole
from app.modules.lost_found.enums import ReportCategory, ReportStatus, ReportType
from app.modules.lost_found.image_service import (
    ImageKitConfigurationError,
    ImageKitDeleteError,
    ImageKitFileNotFoundError,
    ImageKitSigningError,
    ImageKitUploadError,
    InvalidImageError,
    delete_report_image,
    list_report_images,
    upload_report_image,
)
from app.modules.lost_found.matching_service import find_matches
from app.modules.lost_found.schemas import (
    ClaimCreate,
    ClaimReview,
    ClaimResponse,
    MatchResponse,
    PublicImageListResponse,
    PublicImageMetadata,
    ReportCreate,
    ReportResponse,
    ReportUpdate,
)
from app.modules.lost_found.service import (
    ClaimDuplicateError,
    ClaimNotFoundError,
    ClaimOwnershipError,
    ClaimPermissionError,
    ClaimStateError,
    ClaimSelfReviewError,
    ReportCampusMismatchError,
    ReportNotFoundError,
    ReportOwnershipError,
    ReportStateError,
    cancel_claim,
    close_report,
    create_report,
    get_claim,
    get_report,
    iter_matching_reports,
    list_claims,
    list_my_reports,
    list_reports,
    review_claim,
    submit_claim,
    update_report,
)
from app.modules.notifications.schemas import NotificationCreate, NotificationType
from app.modules.notifications.service import create_notification_safely


router = APIRouter(prefix="/lost-found", tags=["Lost & Found"])
write_rate_limit = rate_limit_dependency(
    WRITE_POLICY,
    get_active_campus_user,
)
upload_rate_limit = rate_limit_dependency(
    UPLOAD_POLICY,
    get_active_campus_user,
)
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
UPLOAD_CHUNK_BYTES = 64 * 1024
MAX_MATCH_RESULTS = 100


def get_campus_id(campus_user: dict) -> str:
    """Return campus id."""
    campus_id = campus_user["profile"].get("campusId")
    if not campus_id:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "CAMPUS_NOT_ASSIGNED",
                "message": "Campus is not assigned to this profile.",
            },
        )
    return campus_id


def uid(campus_user: dict) -> str:
    """Perform the uid operation."""
    return campus_user["firebase_user"]["uid"]


def role(campus_user: dict) -> str:
    """Perform the role operation."""
    return campus_user["profile"].get("role")


def notify(user_id: str, event_key: str, title: str, body: str, report_id: str) -> None:
    """Perform the notify operation."""
    create_notification_safely(
        NotificationCreate(
            user_id=user_id,
            type=NotificationType.SYSTEM,
            title=title,
            body=body,
            event_key=event_key,
            data={"reportId": report_id},
        )
    )


@router.post(
    "/reports",
    response_model=ReportResponse,
    status_code=201,
    dependencies=[Depends(write_rate_limit)],
)
def create_lost_found_report(
    payload: ReportCreate,
    campus_user: dict = Depends(get_active_campus_user),
):
    """Create lost found report."""
    campus_id = get_campus_id(campus_user)
    try:
        return create_report(uid(campus_user), campus_id, payload.model_dump())
    except ReportCampusMismatchError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "CAMPUS_MISMATCH", "message": str(exc)},
        ) from exc


@router.get("/reports", response_model=list[ReportResponse])
def list_lost_found_reports(
    report_type: ReportType | None = None,
    category: ReportCategory | None = None,
    report_status: ReportStatus | None = Query(default=None, alias="status"),
    date_from: date | None = None,
    date_to: date | None = None,
    location: str | None = None,
    search: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    start_after: str | None = Query(default=None, min_length=1, max_length=1500),
    campus_user: dict = Depends(get_active_campus_user),
):
    """List lost found reports."""
    campus_id = get_campus_id(campus_user)
    try:
        options = {
            "campus_id": campus_id,
            "report_type": report_type.value if report_type else None,
            "category": category.value if category else None,
            "status": report_status.value if report_status else None,
            "date_from": date_from,
            "date_to": date_to,
            "location": location,
            "search": search,
            "limit": limit,
        }
        if start_after is not None:
            options["start_after"] = start_after
        return list_reports(**options)
    except InvalidPaginationCursorError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PAGINATION_CURSOR", "message": str(exc)},
        ) from exc


@router.get("/reports/my-reports", response_model=list[ReportResponse])
def get_my_reports(
    limit: int = Query(default=50, ge=1, le=100),
    start_after: str | None = Query(default=None, min_length=1, max_length=1500),
    campus_user: dict = Depends(get_active_campus_user),
):
    """Return my reports."""
    try:
        if start_after is None:
            return list_my_reports(
                uid(campus_user),
                get_campus_id(campus_user),
                limit,
            )
        return list_my_reports(
            uid(campus_user),
            get_campus_id(campus_user),
            limit,
            start_after,
        )
    except InvalidPaginationCursorError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PAGINATION_CURSOR", "message": str(exc)},
        ) from exc


@router.get("/reports/{report_id}", response_model=ReportResponse)
def retrieve_report(
    report_id: str, campus_user: dict = Depends(get_active_campus_user)
):
    """Perform the retrieve report operation."""
    try:
        report = get_report(report_id, get_campus_id(campus_user))
    except ReportCampusMismatchError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "CAMPUS_MISMATCH", "message": str(exc)},
        ) from exc
    if report is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "REPORT_NOT_FOUND", "message": "Report does not exist."},
        )
    return report


@router.patch(
    "/reports/{report_id}",
    response_model=ReportResponse,
    dependencies=[Depends(write_rate_limit)],
)
def patch_report(
    report_id: str,
    payload: ReportUpdate,
    campus_user: dict = Depends(get_active_campus_user),
):
    """Perform the patch report operation."""
    try:
        return update_report(
            report_id,
            payload.model_dump(exclude_unset=True),
            get_campus_id(campus_user),
            uid(campus_user),
            role(campus_user),
        )
    except ReportNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "REPORT_NOT_FOUND", "message": str(exc)},
        ) from exc
    except ReportCampusMismatchError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "CAMPUS_MISMATCH", "message": str(exc)},
        ) from exc
    except ReportOwnershipError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "REPORT_NOT_OWNED", "message": str(exc)},
        ) from exc
    except ReportStateError as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "REPORT_INVALID_STATE", "message": str(exc)},
        ) from exc


@router.delete(
    "/reports/{report_id}",
    response_model=ReportResponse,
    dependencies=[Depends(write_rate_limit)],
)
def delete_report(report_id: str, campus_user: dict = Depends(get_active_campus_user)):
    """Delete report."""
    try:
        report = close_report(
            report_id, get_campus_id(campus_user), uid(campus_user), role(campus_user)
        )
        notify(
            report["reporter_uid"],
            f"lost-found-report-resolved:{report_id}",
            "Report resolved",
            "A lost and found report was resolved.",
            report_id,
        )
        return report
    except ReportNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "REPORT_NOT_FOUND", "message": str(exc)},
        ) from exc
    except ReportCampusMismatchError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "CAMPUS_MISMATCH", "message": str(exc)},
        ) from exc
    except ReportOwnershipError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "REPORT_NOT_OWNED", "message": str(exc)},
        ) from exc
    except ReportStateError as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "REPORT_INVALID_STATE", "message": str(exc)},
        ) from exc


@router.post(
    "/reports/{report_id}/images",
    response_model=PublicImageMetadata,
    status_code=201,
    dependencies=[Depends(upload_rate_limit)],
)
async def upload_report_image_endpoint(
    report_id: str,
    file: UploadFile,
    campus_user: dict = Depends(get_active_campus_user),
):
    """Perform the upload report image endpoint operation."""
    try:
        report = get_report(report_id, get_campus_id(campus_user))
    except ReportCampusMismatchError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "CAMPUS_MISMATCH", "message": str(exc)},
        ) from exc
    if report is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "REPORT_NOT_FOUND", "message": "Report does not exist."},
        )
    if report["reporter_uid"] != uid(campus_user) and role(campus_user) not in (
        UserRole.STAFF.value,
        UserRole.ADMIN.value,
    ):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "REPORT_NOT_OWNED",
                "message": "You cannot add images to another user's report.",
            },
        )
    content = bytearray()
    try:
        while True:
            chunk = await file.read(UPLOAD_CHUNK_BYTES)
            if not chunk:
                break
            content.extend(chunk)
            if len(content) > MAX_UPLOAD_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail={
                        "code": "IMAGE_TOO_LARGE",
                        "message": "Image exceeds the 5 MB size limit.",
                    },
                )
    finally:
        await file.close()
    try:
        uploaded = upload_report_image(
            report_id,
            uid(campus_user),
            get_campus_id(campus_user),
            bytes(content),
        )
        return PublicImageMetadata(
            image_id=uploaded["image_id"],
            signed_url=uploaded["signed_url"],
            file_size=uploaded["file_size"],
            mime_type=uploaded["mime_type"],
            uploaded_at=uploaded["uploaded_at"],
        )
    except InvalidImageError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_IMAGE", "message": str(exc)},
        ) from exc
    except ImageKitConfigurationError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "IMAGEKIT_NOT_CONFIGURED", "message": str(exc)},
        ) from exc
    except ImageKitSigningError as exc:
        raise HTTPException(
            status_code=502,
            detail={
                "code": "IMAGEKIT_SIGNING_FAILED",
                "message": "Could not generate a secure image URL.",
            },
        ) from exc
    except ImageKitUploadError as exc:
        raise HTTPException(
            status_code=502,
            detail={"code": "IMAGEKIT_UPLOAD_FAILED", "message": str(exc)},
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "REPORT_NOT_FOUND", "message": str(exc)},
        ) from exc
    except PermissionError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "CAMPUS_MISMATCH", "message": str(exc)},
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=500,
            detail={
                "code": "IMAGE_METADATA_PERSISTENCE_FAILED",
                "message": str(exc),
            },
        ) from exc


@router.get(
    "/reports/{report_id}/images",
    response_model=PublicImageListResponse,
)
def list_images(report_id: str, campus_user: dict = Depends(get_active_campus_user)):
    """List images."""
    try:
        return {"items": list_report_images(report_id, get_campus_id(campus_user))}
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "REPORT_NOT_FOUND", "message": str(exc)},
        ) from exc
    except PermissionError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "CAMPUS_MISMATCH", "message": str(exc)},
        ) from exc
    except ImageKitFileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "IMAGE_NOT_FOUND",
                "message": "A report image is no longer available.",
            },
        ) from exc
    except ImageKitConfigurationError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "IMAGEKIT_NOT_CONFIGURED", "message": str(exc)},
        ) from exc
    except ImageKitSigningError as exc:
        raise HTTPException(
            status_code=502,
            detail={
                "code": "IMAGEKIT_SIGNING_FAILED",
                "message": "Could not generate secure image URLs.",
            },
        ) from exc


@router.delete(
    "/reports/{report_id}/images/{image_id}",
    dependencies=[Depends(upload_rate_limit)],
)
def delete_image(
    report_id: str, image_id: str, campus_user: dict = Depends(get_active_campus_user)
):
    """Delete image."""
    try:
        report = get_report(report_id, get_campus_id(campus_user))
    except ReportCampusMismatchError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "CAMPUS_MISMATCH", "message": str(exc)},
        ) from exc
    if report is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "REPORT_NOT_FOUND", "message": "Report does not exist."},
        )
    if report["reporter_uid"] != uid(campus_user) and role(campus_user) not in (
        UserRole.STAFF.value,
        UserRole.ADMIN.value,
    ):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "REPORT_NOT_OWNED",
                "message": "You cannot delete images from another user's report.",
            },
        )
    try:
        delete_report_image(
            report_id,
            image_id,
            get_campus_id(campus_user),
            actor_uid=uid(campus_user),
        )
        return {"message": "Image deleted."}
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "IMAGE_NOT_FOUND", "message": str(exc)},
        ) from exc
    except ImageKitDeleteError as exc:
        raise HTTPException(
            status_code=502,
            detail={"code": "IMAGEKIT_DELETE_FAILED", "message": str(exc)},
        ) from exc
    except ImageKitConfigurationError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "IMAGEKIT_NOT_CONFIGURED", "message": str(exc)},
        ) from exc


@router.get("/reports/{report_id}/matches", response_model=list[MatchResponse])
def get_matches(
    report_id: str,
    response: Response,
    campus_user: dict = Depends(get_active_campus_user),
):
    """Return matches."""
    campus_id = get_campus_id(campus_user)
    try:
        source = get_report(report_id, campus_id)
    except ReportCampusMismatchError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "CAMPUS_MISMATCH", "message": str(exc)},
        ) from exc
    if source is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "REPORT_NOT_FOUND", "message": "Report does not exist."},
        )
    opposite = (
        ReportType.FOUND.value
        if source["report_type"] == ReportType.LOST.value
        else ReportType.LOST.value
    )

    def notify_match(match: dict, candidate: dict) -> None:
        """Perform the notify match operation."""
        if match["confidence_score"] < 0.75:
            return
        if source["reporter_uid"] != candidate["reporter_uid"]:
            notify(
                source["reporter_uid"],
                f"lost-found-match-owner:{source['id']}:{candidate['id']}",
                "Potential lost and found match",
                "A high-confidence potential match was found for your report.",
                source["id"],
            )
        notify(
            candidate["reporter_uid"],
            f"lost-found-match:{report_id}:{candidate['id']}",
            "Potential lost and found match",
            "A high-confidence potential match was found for your report.",
            candidate["id"],
        )

    ranked_matches = find_matches(
        source,
        iter_matching_reports(campus_id=campus_id, report_type=opposite),
        max_results=MAX_MATCH_RESULTS + 1,
        on_match=notify_match,
    )
    response.headers["X-Matches-Truncated"] = str(
        len(ranked_matches) > MAX_MATCH_RESULTS
    ).lower()
    matches = ranked_matches[:MAX_MATCH_RESULTS]
    return matches


@router.post(
    "/reports/{report_id}/claims",
    response_model=ClaimResponse,
    status_code=201,
    dependencies=[Depends(write_rate_limit)],
)
def create_claim(
    report_id: str,
    payload: ClaimCreate,
    campus_user: dict = Depends(get_active_campus_user),
):
    """Create claim."""
    try:
        claim = submit_claim(
            report_id,
            uid(campus_user),
            get_campus_id(campus_user),
            payload.model_dump(),
        )
        report = get_report(report_id, get_campus_id(campus_user))
        notify(
            report["reporter_uid"],
            f"lost-found-claim:{claim['id']}",
            "New ownership claim",
            "A claim was submitted for your report.",
            report_id,
        )
        return claim
    except ReportNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "REPORT_NOT_FOUND", "message": str(exc)},
        ) from exc
    except (ReportCampusMismatchError, ClaimOwnershipError) as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "CLAIM_FORBIDDEN", "message": str(exc)},
        ) from exc
    except ReportStateError as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "REPORT_NOT_CLAIMABLE", "message": str(exc)},
        ) from exc
    except ClaimDuplicateError as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "DUPLICATE_CLAIM", "message": str(exc)},
        ) from exc


@router.get("/reports/{report_id}/claims", response_model=list[ClaimResponse])
def get_report_claims(
    report_id: str,
    limit: int = Query(default=50, ge=1, le=100),
    start_after: str | None = Query(default=None, min_length=1, max_length=1500),
    campus_user: dict = Depends(get_active_campus_user),
):
    """Return report claims."""
    try:
        if limit == 50 and start_after is None:
            return list_claims(
                report_id,
                get_campus_id(campus_user),
                uid(campus_user),
                role(campus_user),
            )
        return list_claims(
            report_id,
            get_campus_id(campus_user),
            uid(campus_user),
            role(campus_user),
            limit,
            start_after,
        )
    except InvalidPaginationCursorError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PAGINATION_CURSOR", "message": str(exc)},
        ) from exc
    except ReportNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "REPORT_NOT_FOUND", "message": str(exc)},
        ) from exc
    except ReportCampusMismatchError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "CAMPUS_MISMATCH", "message": str(exc)},
        ) from exc
    except ClaimPermissionError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "CLAIM_ACCESS_FORBIDDEN", "message": str(exc)},
        ) from exc


@router.get("/claims/{claim_id}", response_model=ClaimResponse)
def retrieve_claim(claim_id: str, campus_user: dict = Depends(get_active_campus_user)):
    """Perform the retrieve claim operation."""
    try:
        claim = get_claim(
            claim_id,
            get_campus_id(campus_user),
            uid(campus_user),
            role(campus_user),
        )
    except ReportCampusMismatchError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "CAMPUS_MISMATCH", "message": str(exc)},
        ) from exc
    except ClaimPermissionError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "CLAIM_ACCESS_FORBIDDEN", "message": str(exc)},
        ) from exc
    if claim is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "CLAIM_NOT_FOUND", "message": "Claim does not exist."},
        )
    return claim


@router.patch(
    "/claims/{claim_id}/review",
    response_model=ClaimResponse,
    dependencies=[Depends(write_rate_limit)],
)
def review_lost_found_claim(
    claim_id: str,
    payload: ClaimReview,
    campus_user: dict = Depends(get_active_campus_user),
):
    """Perform the review lost found claim operation."""
    try:
        claim = review_claim(
            claim_id,
            uid(campus_user),
            role(campus_user),
            get_campus_id(campus_user),
            payload.model_dump(),
        )
        decision = claim["status"]
        notify(
            claim["claimant_uid"],
            f"lost-found-claim-{decision.lower()}:{claim_id}",
            f"Claim {decision.lower()}",
            f"Your lost and found claim was {decision.lower()}.",
            claim["report_id"],
        )
        report = get_report(claim["report_id"], get_campus_id(campus_user))
        if report is not None and report["reporter_uid"] != claim["claimant_uid"]:
            notify(
                report["reporter_uid"],
                f"lost-found-claim-{decision.lower()}-owner:{claim_id}",
                f"Claim {decision.lower()}",
                f"A claim for your report was {decision.lower()}.",
                claim["report_id"],
            )
        for competing_uid in claim.pop("_competing_claimant_uids", []):
            if decision == "APPROVED":
                notify(
                    competing_uid,
                    f"lost-found-claim-rejected-competing:{claim_id}:{competing_uid}",
                    "Claim rejected",
                    "Your competing lost and found claim was rejected "
                    "after another claim was approved.",
                    claim["report_id"],
                )
        return claim
    except ClaimPermissionError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "CLAIM_REVIEW_FORBIDDEN", "message": str(exc)},
        ) from exc
    except ClaimSelfReviewError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "CLAIM_SELF_REVIEW", "message": str(exc)},
        ) from exc
    except ClaimNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "CLAIM_NOT_FOUND", "message": str(exc)},
        ) from exc
    except ReportNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "REPORT_NOT_FOUND", "message": str(exc)},
        ) from exc
    except (ReportCampusMismatchError, ClaimStateError) as exc:
        status_code = 403 if isinstance(exc, ReportCampusMismatchError) else 409
        raise HTTPException(
            status_code=status_code,
            detail={"code": "CLAIM_INVALID_STATE", "message": str(exc)},
        ) from exc
    except ReportStateError as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "REPORT_NOT_CLAIMABLE", "message": str(exc)},
        ) from exc


@router.post(
    "/claims/{claim_id}/cancel",
    response_model=ClaimResponse,
    dependencies=[Depends(write_rate_limit)],
)
def cancel_lost_found_claim(
    claim_id: str, campus_user: dict = Depends(get_active_campus_user)
):
    """Perform the cancel lost found claim operation."""
    try:
        claim = cancel_claim(
            claim_id,
            uid(campus_user),
            role(campus_user),
            get_campus_id(campus_user),
        )
        notify(
            claim["claimant_uid"],
            f"lost-found-claim-cancelled:{claim_id}",
            "Claim cancelled",
            "A lost and found claim was cancelled.",
            claim["report_id"],
        )
        report = get_report(claim["report_id"], get_campus_id(campus_user))
        if report is not None and report["reporter_uid"] != claim["claimant_uid"]:
            notify(
                report["reporter_uid"],
                f"lost-found-claim-cancelled-owner:{claim_id}",
                "Claim cancelled",
                "A claim for your report was cancelled.",
                claim["report_id"],
            )
        return claim
    except ClaimNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "CLAIM_NOT_FOUND", "message": str(exc)},
        ) from exc
    except ReportNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "REPORT_NOT_FOUND", "message": str(exc)},
        ) from exc
    except ReportCampusMismatchError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "CAMPUS_MISMATCH", "message": str(exc)},
        ) from exc
    except ClaimOwnershipError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "CLAIM_NOT_OWNED", "message": str(exc)},
        ) from exc
    except ClaimStateError as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "CLAIM_INVALID_STATE", "message": str(exc)},
        ) from exc
    except ReportStateError as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "REPORT_NOT_CANCELLABLE", "message": str(exc)},
        ) from exc
