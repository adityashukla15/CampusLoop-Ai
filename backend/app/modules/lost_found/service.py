"""Provide service application functionality."""

from datetime import date
from collections.abc import Iterator
from typing import Any

from firebase_admin import firestore

from app.core.firestore_pagination import apply_document_id_cursor
from app.database.firestore import get_firestore_client
from app.modules.auth.enums import UserRole
from app.modules.lost_found.enums import ReportStatus


REPORTS_COLLECTION = "lost_found_reports"
CLAIMS_COLLECTION = "lost_found_claims"
AUDIT_COLLECTION = "lost_found_audit_logs"
MAX_ACTIVE_CLAIMS_CLOSED_PER_TRANSACTION = 249
MAX_COMPETING_CLAIMS_APPROVED_PER_TRANSACTION = 248
TERMINAL_REPORT_STATUSES = (
    ReportStatus.CLOSED.value,
    ReportStatus.RESOLVED.value,
    ReportStatus.MATCHED.value,
)


class ReportNotFoundError(Exception):
    """Represent ReportNotFoundError data and behavior."""

    pass


class ReportCampusMismatchError(Exception):
    """Represent ReportCampusMismatchError data and behavior."""

    pass


class ReportOwnershipError(Exception):
    """Represent ReportOwnershipError data and behavior."""

    pass


class ClaimNotFoundError(Exception):
    """Represent ClaimNotFoundError data and behavior."""

    pass


class ClaimOwnershipError(Exception):
    """Represent ClaimOwnershipError data and behavior."""

    pass


class ClaimDuplicateError(Exception):
    """Represent ClaimDuplicateError data and behavior."""

    pass


class ClaimStateError(Exception):
    """Represent ClaimStateError data and behavior."""

    pass


class ClaimPermissionError(Exception):
    """Represent ClaimPermissionError data and behavior."""

    pass


class ClaimSelfReviewError(Exception):
    """Represent ClaimSelfReviewError data and behavior."""

    pass


class ReportStateError(Exception):
    """Represent ReportStateError data and behavior."""

    pass


def serialize_report(report_id: str, data: dict[str, Any]) -> dict[str, Any]:
    """Perform the serialize report operation."""
    lost_found_date = data["lostFoundDate"]
    if isinstance(lost_found_date, date) and not hasattr(lost_found_date, "hour"):
        normalized_date = lost_found_date
    elif isinstance(lost_found_date, str):
        normalized_date = date.fromisoformat(lost_found_date)
    else:
        normalized_date = (
            lost_found_date.date()
            if hasattr(lost_found_date, "date")
            else lost_found_date
        )

    public_images = [
        {
            "image_id": image.get("image_id"),
            "signed_url": None,
            "file_size": image.get("file_size", 0),
            "mime_type": image.get("mime_type", "application/octet-stream"),
            "uploaded_at": image.get("uploaded_at"),
        }
        for image in data.get("images", [])
    ]
    return {
        "id": report_id,
        "reporter_uid": data["reporterUid"],
        "campus_id": data["campusId"],
        "report_type": data["reportType"],
        "item_title": data["itemTitle"],
        "description": data["description"],
        "category": data["category"],
        "location": data["location"],
        "lost_found_date": normalized_date,
        "item_characteristics": data.get("itemCharacteristics", {}),
        "images": public_images,
        "status": data["status"],
        "created_at": data["createdAt"],
        "updated_at": data["updatedAt"],
    }


def serialize_claim(claim_id: str, data: dict[str, Any]) -> dict[str, Any]:
    """Perform the serialize claim operation."""
    return {
        "id": claim_id,
        "report_id": data["reportId"],
        "claimant_uid": data["claimantUid"],
        "campus_id": data["campusId"],
        "message": data["message"],
        "evidence": data.get("evidence", {}),
        "status": data["status"],
        "reviewer_uid": data.get("reviewerUid"),
        "review_note": data.get("reviewNote"),
        "reviewed_at": data.get("reviewedAt"),
        "created_at": data["createdAt"],
        "updated_at": data["updatedAt"],
    }


def _campus_id_for_profile(campus_user: dict[str, Any]) -> str:
    """Perform the campus id for profile operation."""
    campus_id = campus_user["profile"].get("campusId")
    if not campus_id:
        raise ReportCampusMismatchError("Campus is not assigned to this profile.")
    return campus_id


def create_report(
    reporter_uid: str, campus_id: str, report_data: dict[str, Any]
) -> dict[str, Any]:
    """Create report."""
    db = get_firestore_client()
    report_ref = db.collection(REPORTS_COLLECTION).document()
    audit_ref = db.collection(AUDIT_COLLECTION).document()
    document_data = {
        "reporterUid": reporter_uid,
        "campusId": campus_id,
        "reportType": report_data["report_type"].value
        if hasattr(report_data["report_type"], "value")
        else report_data["report_type"],
        "itemTitle": report_data["item_title"].strip(),
        "description": report_data["description"].strip(),
        "category": report_data["category"].value
        if hasattr(report_data["category"], "value")
        else report_data["category"],
        "location": report_data["location"].strip(),
        "lostFoundDate": report_data["lost_found_date"].isoformat()
        if hasattr(report_data["lost_found_date"], "isoformat")
        else report_data["lost_found_date"],
        "itemCharacteristics": report_data.get("item_characteristics", {}),
        "images": [],
        "status": ReportStatus.OPEN.value,
        "createdAt": firestore.SERVER_TIMESTAMP,
        "updatedAt": firestore.SERVER_TIMESTAMP,
    }
    transaction = db.transaction()

    @firestore.transactional
    def create_transaction(transaction):
        """Create transaction."""
        transaction.set(report_ref, document_data)
        transaction.set(
            audit_ref,
            {
                "claimId": None,
                "reportId": report_ref.id,
                "actorUid": reporter_uid,
                "action": "REPORT_CREATED",
                "campusId": campus_id,
                "details": {},
                "createdAt": firestore.SERVER_TIMESTAMP,
            },
        )

    create_transaction(transaction)
    snapshot = report_ref.get()
    if not snapshot.exists:
        raise RuntimeError("Report creation could not be verified.")
    return serialize_report(snapshot.id, snapshot.to_dict())


def get_report(report_id: str, campus_id: str | None = None) -> dict[str, Any] | None:
    """Return report."""
    db = get_firestore_client()
    snapshot = db.collection(REPORTS_COLLECTION).document(report_id).get()
    if not snapshot.exists:
        return None
    data = snapshot.to_dict()
    if campus_id is not None and data.get("campusId") != campus_id:
        raise ReportCampusMismatchError("Report belongs to another campus.")
    return serialize_report(snapshot.id, data)


def list_reports(
    campus_id: str,
    report_type: str | None = None,
    category: str | None = None,
    status: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    location: str | None = None,
    search: str | None = None,
    limit: int = 50,
    start_after: str | None = None,
) -> list[dict[str, Any]]:
    """List reports."""
    if not 1 <= limit <= 100:
        raise ValueError("Report limit must be between 1 and 100.")

    db = get_firestore_client()
    query = db.collection(REPORTS_COLLECTION).where("campusId", "==", campus_id)
    if report_type:
        query = query.where("reportType", "==", report_type)
    if category:
        query = query.where("category", "==", category)
    if status:
        query = query.where("status", "==", status)
    if location:
        query = query.where("location", "==", location)
    if date_from:
        query = query.where("lostFoundDate", ">=", date_from.isoformat())
    if date_to:
        query = query.where("lostFoundDate", "<=", date_to.isoformat())
    keyword = search.strip().lower() if search else None
    query = apply_document_id_cursor(
        query,
        db,
        REPORTS_COLLECTION,
        start_after,
        lambda data: (
            data.get("campusId") == campus_id
            and (report_type is None or data.get("reportType") == report_type)
            and (category is None or data.get("category") == category)
            and (status is None or data.get("status") == status)
            and (
                date_from is None
                or data.get("lostFoundDate", "") >= date_from.isoformat()
            )
            and (
                date_to is None or data.get("lostFoundDate", "") <= date_to.isoformat()
            )
            and (location is None or data.get("location") == location)
            and (
                keyword is None
                or keyword
                in (
                    f"{data.get('itemTitle', '')} {data.get('description', '')}"
                ).lower()
            )
        ),
        order_by_fields=(
            (("lostFoundDate", firestore.Query.ASCENDING),)
            if date_from is not None or date_to is not None
            else ()
        ),
    )
    snapshots = query.limit(limit).stream()
    results = []
    for snapshot in snapshots:
        data = snapshot.to_dict()
        if keyword:
            searchable = (
                f"{data.get('itemTitle', '')} {data.get('description', '')}".lower()
            )
            if keyword not in searchable:
                continue
        results.append(serialize_report(snapshot.id, data))
    return results


def iter_matching_reports(
    campus_id: str,
    report_type: str,
    page_size: int = 100,
) -> Iterator[dict[str, Any]]:
    """Yield every eligible candidate from bounded, deterministic Firestore pages."""
    if page_size < 1 or page_size > 250:
        raise ValueError("Matching candidate page size must be between 1 and 250.")
    db = get_firestore_client()
    collection = db.collection(REPORTS_COLLECTION)
    cursor = None
    while True:
        query = (
            collection.where("campusId", "==", campus_id)
            .where("reportType", "==", report_type)
            .where("status", "==", ReportStatus.OPEN.value)
            .order_by("createdAt", direction=firestore.Query.DESCENDING)
            .limit(page_size)
        )
        if cursor is not None:
            query = query.start_after(cursor)
        page = list(query.stream())
        for item in page:
            yield serialize_report(item.id, item.to_dict())
        if len(page) < page_size:
            break
        cursor = page[-1]


def list_my_reports(
    reporter_uid: str,
    campus_id: str,
    limit: int = 50,
    start_after: str | None = None,
) -> list[dict[str, Any]]:
    """List my reports."""
    if not 1 <= limit <= 100:
        raise ValueError("Report limit must be between 1 and 100.")

    db = get_firestore_client()
    query = (
        db.collection(REPORTS_COLLECTION)
        .where("campusId", "==", campus_id)
        .where("reporterUid", "==", reporter_uid)
    )
    query = apply_document_id_cursor(
        query,
        db,
        REPORTS_COLLECTION,
        start_after,
        lambda data: (
            data.get("campusId") == campus_id
            and data.get("reporterUid") == reporter_uid
        ),
    )
    snapshots = query.limit(limit).stream()
    return [serialize_report(snapshot.id, snapshot.to_dict()) for snapshot in snapshots]


def update_report(
    report_id: str,
    update_data: dict[str, Any],
    campus_id: str,
    requester_uid: str,
    requester_role: str,
) -> dict[str, Any]:
    """Update report."""
    db = get_firestore_client()
    report_ref = db.collection(REPORTS_COLLECTION).document(report_id)
    if "status" in update_data:
        raise ReportStateError("Report status cannot be changed through this update.")
    field_map = {
        "item_title": "itemTitle",
        "description": "description",
        "category": "category",
        "location": "location",
        "lost_found_date": "lostFoundDate",
        "item_characteristics": "itemCharacteristics",
    }
    document_update = {}
    for key, value in update_data.items():
        if hasattr(value, "value"):
            value = value.value
        if key == "lost_found_date":
            value = value.isoformat() if hasattr(value, "isoformat") else value
        document_update[field_map[key]] = value
    document_update["updatedAt"] = firestore.SERVER_TIMESTAMP
    audit_ref = db.collection(AUDIT_COLLECTION).document()
    transaction = db.transaction()

    @firestore.transactional
    def update_transaction(transaction):
        """Update transaction."""
        snapshot = report_ref.get(transaction=transaction)
        if not snapshot.exists:
            raise ReportNotFoundError("Report does not exist.")
        data = snapshot.to_dict()
        if data.get("campusId") != campus_id:
            raise ReportCampusMismatchError("Report belongs to another campus.")
        if data.get("reporterUid") != requester_uid and requester_role not in (
            UserRole.STAFF.value,
            UserRole.ADMIN.value,
        ):
            raise ReportOwnershipError("You cannot update another user's report.")
        transaction.update(report_ref, document_update)
        transaction.set(
            audit_ref,
            {
                "claimId": None,
                "reportId": report_id,
                "actorUid": requester_uid,
                "action": "REPORT_UPDATED",
                "campusId": campus_id,
                "details": {
                    "fields": sorted(
                        key for key in document_update if key != "updatedAt"
                    )
                },
                "createdAt": firestore.SERVER_TIMESTAMP,
            },
        )

    update_transaction(transaction)
    updated = report_ref.get()
    if not updated.exists:
        raise RuntimeError("Report update could not be verified.")
    return serialize_report(updated.id, updated.to_dict())


def close_report(
    report_id: str, campus_id: str, requester_uid: str, requester_role: str
) -> dict[str, Any]:
    """Perform the close report operation."""
    db = get_firestore_client()
    report_ref = db.collection(REPORTS_COLLECTION).document(report_id)
    claims_query = (
        db.collection(CLAIMS_COLLECTION)
        .where("reportId", "==", report_id)
        .where("campusId", "==", campus_id)
        .where("status", "in", ["PENDING", "DISPUTED"])
        .limit(MAX_ACTIVE_CLAIMS_CLOSED_PER_TRANSACTION + 1)
    )
    report_audit_ref = db.collection(AUDIT_COLLECTION).document()
    transaction = db.transaction()

    @firestore.transactional
    def close_transaction(transaction):
        """Perform the close transaction operation."""
        latest = report_ref.get(transaction=transaction)
        if not latest.exists:
            raise ReportNotFoundError("Report does not exist.")
        latest_data = latest.to_dict()
        if latest_data.get("campusId") != campus_id:
            raise ReportCampusMismatchError("Report belongs to another campus.")
        if latest_data.get("reporterUid") != requester_uid and requester_role not in (
            UserRole.STAFF.value,
            UserRole.ADMIN.value,
        ):
            raise ReportOwnershipError("You cannot close another user's report.")
        if latest_data.get("status") in TERMINAL_REPORT_STATUSES:
            raise ReportStateError("This report is already terminal.")

        active_claims = list(claims_query.stream(transaction=transaction))
        if len(active_claims) > MAX_ACTIVE_CLAIMS_CLOSED_PER_TRANSACTION:
            raise ReportStateError(
                "This report has too many active claims to close atomically; contact staff for assistance."
            )

        # All transaction reads and queries are complete before this point.
        transaction.update(
            report_ref,
            {
                "status": ReportStatus.CLOSED.value,
                "updatedAt": firestore.SERVER_TIMESTAMP,
            },
        )
        transaction.set(
            report_audit_ref,
            {
                "claimId": None,
                "reportId": report_id,
                "actorUid": requester_uid,
                "action": "REPORT_CLOSED",
                "campusId": campus_id,
                "details": {"cancelledClaimIds": [claim.id for claim in active_claims]},
                "createdAt": firestore.SERVER_TIMESTAMP,
            },
        )
        for claim in active_claims:
            claim_data = claim.to_dict()
            transaction.update(
                claim.reference,
                {
                    "status": "CANCELLED",
                    "reviewerUid": requester_uid,
                    "reviewNote": "Claim cancelled because the report was closed.",
                    "reviewedAt": firestore.SERVER_TIMESTAMP,
                    "updatedAt": firestore.SERVER_TIMESTAMP,
                },
            )
            transaction.set(
                db.collection(AUDIT_COLLECTION).document(),
                {
                    "claimId": claim.id,
                    "reportId": report_id,
                    "actorUid": requester_uid,
                    "action": "CLAIM_CANCELLED_REPORT_CLOSED",
                    "campusId": campus_id,
                    "details": {"previousStatus": claim_data.get("status")},
                    "createdAt": firestore.SERVER_TIMESTAMP,
                },
            )

    close_transaction(transaction)
    updated = report_ref.get()
    if not updated.exists:
        raise RuntimeError("Report closure could not be verified.")
    return serialize_report(updated.id, updated.to_dict())


def submit_claim(
    report_id: str, claimant_uid: str, campus_id: str, claim_data: dict[str, Any]
) -> dict[str, Any]:
    """Perform the submit claim operation."""
    db = get_firestore_client()
    report_ref = db.collection(REPORTS_COLLECTION).document(report_id)
    report_snapshot = report_ref.get()
    if not report_snapshot.exists:
        raise ReportNotFoundError("Report does not exist.")
    report_data = report_snapshot.to_dict()
    if report_data.get("campusId") != campus_id:
        raise ReportCampusMismatchError("Report belongs to another campus.")
    if report_data.get("reporterUid") == claimant_uid:
        raise ClaimOwnershipError("A user cannot claim their own report.")
    if report_data.get("status") in TERMINAL_REPORT_STATUSES:
        raise ReportStateError("Claims cannot be submitted against a terminal report.")

    claim_ref = db.collection(CLAIMS_COLLECTION).document()
    document_data = {
        "reportId": report_id,
        "claimantUid": claimant_uid,
        "campusId": campus_id,
        "message": claim_data["message"].strip(),
        "evidence": claim_data.get("evidence", {}),
        "status": "PENDING",
        "reviewerUid": None,
        "reviewNote": None,
        "reviewedAt": None,
        "createdAt": firestore.SERVER_TIMESTAMP,
        "updatedAt": firestore.SERVER_TIMESTAMP,
    }
    transaction = db.transaction()

    @firestore.transactional
    def submit_transaction(transaction):
        """Perform the submit transaction operation."""
        latest_report = report_ref.get(transaction=transaction)
        if not latest_report.exists:
            raise ReportNotFoundError("Report does not exist.")
        latest_data = latest_report.to_dict()
        if latest_data.get("campusId") != campus_id:
            raise ReportCampusMismatchError("Report belongs to another campus.")
        if latest_data.get("reporterUid") == claimant_uid:
            raise ClaimOwnershipError("A user cannot claim their own report.")
        if latest_data.get("status") in TERMINAL_REPORT_STATUSES:
            raise ReportStateError(
                "Claims cannot be submitted against a terminal report."
            )
        existing = (
            db.collection(CLAIMS_COLLECTION)
            .where("reportId", "==", report_id)
            .where("claimantUid", "==", claimant_uid)
            .where("status", "in", ["PENDING", "DISPUTED"])
            .limit(1)
            .stream(transaction=transaction)
        )
        if next(iter(existing), None) is not None:
            raise ClaimDuplicateError("An active claim already exists.")
        transaction.set(claim_ref, document_data)
        transaction.update(
            report_ref,
            {
                "status": ReportStatus.CLAIM_PENDING.value,
                "updatedAt": firestore.SERVER_TIMESTAMP,
            },
        )
        transaction.set(
            db.collection(AUDIT_COLLECTION).document(),
            {
                "claimId": claim_ref.id,
                "reportId": report_id,
                "actorUid": claimant_uid,
                "action": "CLAIM_SUBMITTED",
                "campusId": campus_id,
                "details": {},
                "createdAt": firestore.SERVER_TIMESTAMP,
            },
        )

    submit_transaction(transaction)
    snapshot = claim_ref.get()
    if not snapshot.exists:
        raise RuntimeError("Claim creation could not be verified.")
    return serialize_claim(snapshot.id, snapshot.to_dict())


def list_claims(
    report_id: str,
    campus_id: str,
    requester_uid: str,
    requester_role: str,
    limit: int = 50,
    start_after: str | None = None,
) -> list[dict[str, Any]]:
    """List claims."""
    if not 1 <= limit <= 100:
        raise ValueError("Claim limit must be between 1 and 100.")

    db = get_firestore_client()
    report = db.collection(REPORTS_COLLECTION).document(report_id).get()
    if not report.exists:
        raise ReportNotFoundError("Report does not exist.")
    report_data = report.to_dict()
    if report_data.get("campusId") != campus_id:
        raise ReportCampusMismatchError("Report belongs to another campus.")
    claims_query = (
        db.collection(CLAIMS_COLLECTION)
        .where("reportId", "==", report_id)
        .where("campusId", "==", campus_id)
    )
    is_privileged = report_data.get(
        "reporterUid"
    ) == requester_uid or requester_role in (UserRole.STAFF.value, UserRole.ADMIN.value)
    if not is_privileged:
        claims_query = claims_query.where(
            "claimantUid",
            "==",
            requester_uid,
        )
        claims_query = apply_document_id_cursor(
            claims_query,
            db,
            CLAIMS_COLLECTION,
            start_after,
            lambda data: (
                data.get("reportId") == report_id
                and data.get("campusId") == campus_id
                and data.get("claimantUid") == requester_uid
            ),
        )
        snapshots = list(claims_query.limit(limit).stream())
        if not snapshots:
            raise ClaimPermissionError(
                "Only the report owner, a claimant on this report, staff, or administrators may view claims."
            )
    else:
        claims_query = apply_document_id_cursor(
            claims_query,
            db,
            CLAIMS_COLLECTION,
            start_after,
            lambda data: (
                data.get("reportId") == report_id and data.get("campusId") == campus_id
            ),
        )
        snapshots = claims_query.limit(limit).stream()
    return [serialize_claim(snapshot.id, snapshot.to_dict()) for snapshot in snapshots]


def get_claim(
    claim_id: str,
    campus_id: str,
    requester_uid: str,
    requester_role: str,
) -> dict[str, Any] | None:
    """Return claim."""
    db = get_firestore_client()
    snapshot = db.collection(CLAIMS_COLLECTION).document(claim_id).get()
    if not snapshot.exists:
        return None
    data = snapshot.to_dict()
    if data.get("campusId") != campus_id:
        raise ReportCampusMismatchError("Claim belongs to another campus.")
    report_id = data.get("reportId")
    if not report_id:
        return None
    report_snapshot = db.collection(REPORTS_COLLECTION).document(report_id).get()
    if not report_snapshot.exists:
        return None
    report_data = report_snapshot.to_dict()
    if report_data.get("campusId") != campus_id:
        raise ReportCampusMismatchError("Report belongs to another campus.")
    if (
        data.get("claimantUid") != requester_uid
        and report_data.get("reporterUid") != requester_uid
        and requester_role not in (UserRole.STAFF.value, UserRole.ADMIN.value)
    ):
        raise ClaimPermissionError("You are not authorized to view this claim.")
    return serialize_claim(snapshot.id, data)


def review_claim(
    claim_id: str,
    reviewer_uid: str,
    reviewer_role: str,
    campus_id: str,
    review_data: dict[str, Any],
) -> dict[str, Any]:
    """Perform the review claim operation."""
    if reviewer_role not in (UserRole.STAFF.value, UserRole.ADMIN.value):
        raise ClaimPermissionError("Only staff and administrators can review claims.")
    db = get_firestore_client()
    claim_ref = db.collection(CLAIMS_COLLECTION).document(claim_id)
    decision = (
        review_data["decision"].value
        if hasattr(review_data["decision"], "value")
        else review_data["decision"]
    )
    if decision not in ("APPROVED", "REJECTED", "DISPUTED"):
        raise ClaimStateError("Invalid claim review decision.")
    transaction = db.transaction()

    @firestore.transactional
    def review_transaction(transaction):
        """Perform the review transaction operation."""
        latest_claim = claim_ref.get(transaction=transaction)
        if not latest_claim.exists:
            raise ClaimNotFoundError("Claim does not exist.")
        latest_claim_data = latest_claim.to_dict()
        if latest_claim_data.get("campusId") != campus_id:
            raise ReportCampusMismatchError("Claim belongs to another campus.")
        if latest_claim_data.get("claimantUid") == reviewer_uid:
            raise ClaimSelfReviewError("A claimant cannot review their own claim.")
        if latest_claim_data.get("status") != "PENDING":
            raise ClaimStateError("Only pending claims can be reviewed.")
        report_id = latest_claim_data["reportId"]
        report_ref = db.collection(REPORTS_COLLECTION).document(report_id)
        report_snapshot = report_ref.get(transaction=transaction)
        if not report_snapshot.exists:
            raise ReportNotFoundError("Report does not exist.")
        report_data = report_snapshot.to_dict()
        if report_data.get("campusId") != campus_id:
            raise ReportCampusMismatchError("Report belongs to another campus.")
        if report_data.get("status") in TERMINAL_REPORT_STATUSES:
            raise ReportStateError("This report is already terminal.")

        competing = (
            db.collection(CLAIMS_COLLECTION)
            .where("reportId", "==", report_id)
            .where("campusId", "==", campus_id)
            .where("status", "in", ["PENDING", "DISPUTED"])
            .limit(MAX_COMPETING_CLAIMS_APPROVED_PER_TRANSACTION + 2)
            .stream(transaction=transaction)
        )
        competing_claims = []
        competing_claimant_uids = []
        seen_claimant_uids = set()
        has_other_actionable = False
        for competitor in competing:
            competitor_data = competitor.to_dict()
            if competitor.id == claim_id:
                continue
            if competitor_data.get("status") in ("PENDING", "DISPUTED"):
                competing_claims.append((competitor, competitor_data))
                has_other_actionable = True
                competitor_uid = competitor_data.get("claimantUid")
                if competitor_uid and competitor_uid not in seen_claimant_uids:
                    seen_claimant_uids.add(competitor_uid)
                    competing_claimant_uids.append(competitor_uid)
        if (
            decision == "APPROVED"
            and len(competing_claims) > MAX_COMPETING_CLAIMS_APPROVED_PER_TRANSACTION
        ):
            raise ClaimStateError(
                "This report has too many competing claims to approve atomically; contact staff for assistance."
            )

        # All transaction reads and queries are complete before this point.
        transaction.update(
            claim_ref,
            {
                "status": decision,
                "reviewerUid": reviewer_uid,
                "reviewNote": review_data.get("review_note"),
                "reviewedAt": firestore.SERVER_TIMESTAMP,
                "updatedAt": firestore.SERVER_TIMESTAMP,
            },
        )
        transaction.set(
            db.collection(AUDIT_COLLECTION).document(),
            {
                "claimId": claim_id,
                "reportId": report_id,
                "actorUid": reviewer_uid,
                "action": f"CLAIM_{decision}",
                "campusId": campus_id,
                "details": {"reviewNote": review_data.get("review_note")},
                "createdAt": firestore.SERVER_TIMESTAMP,
            },
        )

        if decision == "APPROVED":
            for competitor, _ in competing_claims:
                transaction.update(
                    competitor.reference,
                    {
                        "status": "REJECTED",
                        "reviewerUid": reviewer_uid,
                        "reviewNote": "Rejected automatically after another claim was approved.",
                        "reviewedAt": firestore.SERVER_TIMESTAMP,
                        "updatedAt": firestore.SERVER_TIMESTAMP,
                    },
                )
                transaction.set(
                    db.collection(AUDIT_COLLECTION).document(),
                    {
                        "claimId": competitor.id,
                        "reportId": report_id,
                        "actorUid": reviewer_uid,
                        "action": "CLAIM_REJECTED_COMPETING",
                        "campusId": campus_id,
                        "details": {"approvedClaimId": claim_id},
                        "createdAt": firestore.SERVER_TIMESTAMP,
                    },
                )

        if decision == "APPROVED":
            transaction.update(
                report_ref,
                {
                    "status": ReportStatus.RESOLVED.value,
                    "updatedAt": firestore.SERVER_TIMESTAMP,
                },
            )
        elif decision == "REJECTED":
            if not has_other_actionable:
                transaction.update(
                    report_ref,
                    {
                        "status": ReportStatus.OPEN.value,
                        "updatedAt": firestore.SERVER_TIMESTAMP,
                    },
                )
        elif decision == "DISPUTED":
            transaction.update(
                report_ref,
                {
                    "status": ReportStatus.CLAIM_PENDING.value,
                    "updatedAt": firestore.SERVER_TIMESTAMP,
                },
            )

        return competing_claimant_uids

    competing_claimant_uids = review_transaction(transaction)
    updated = claim_ref.get()
    response = serialize_claim(updated.id, updated.to_dict())
    response["_competing_claimant_uids"] = competing_claimant_uids
    return response


def cancel_claim(
    claim_id: str,
    requester_uid: str,
    requester_role: str,
    campus_id: str,
) -> dict[str, Any]:
    """Perform the cancel claim operation."""
    db = get_firestore_client()
    claim_ref = db.collection(CLAIMS_COLLECTION).document(claim_id)
    transaction = db.transaction()

    @firestore.transactional
    def cancel_transaction(transaction):
        """Perform the cancel transaction operation."""
        latest = claim_ref.get(transaction=transaction)
        if not latest.exists:
            raise ClaimNotFoundError("Claim does not exist.")
        latest_data = latest.to_dict()
        if latest_data.get("campusId") != campus_id:
            raise ReportCampusMismatchError("Claim belongs to another campus.")
        if latest_data.get("claimantUid") != requester_uid and requester_role not in (
            UserRole.STAFF.value,
            UserRole.ADMIN.value,
        ):
            raise ClaimOwnershipError("You cannot cancel another user's claim.")
        if latest_data.get("status") not in ("PENDING", "DISPUTED"):
            raise ClaimStateError("This claim cannot be cancelled.")
        report_id = latest_data["reportId"]
        report_ref = db.collection(REPORTS_COLLECTION).document(report_id)
        report_snapshot = report_ref.get(transaction=transaction)
        if not report_snapshot.exists:
            raise ReportNotFoundError("Report does not exist.")
        report_data = report_snapshot.to_dict()
        if report_data.get("campusId") != campus_id:
            raise ReportCampusMismatchError("Report belongs to another campus.")
        if report_data.get("status") in TERMINAL_REPORT_STATUSES:
            raise ReportStateError("This report is already terminal.")

        competitors = (
            db.collection(CLAIMS_COLLECTION)
            .where("reportId", "==", report_id)
            .where("campusId", "==", campus_id)
            .where("status", "in", ["PENDING", "DISPUTED"])
            .limit(2)
            .stream(transaction=transaction)
        )
        has_actionable = any(
            competitor.id != claim_id
            and competitor.to_dict().get("status") in ("PENDING", "DISPUTED")
            for competitor in competitors
        )

        # All transaction reads and queries are complete before this point.
        transaction.update(
            claim_ref,
            {
                "status": "CANCELLED",
                "updatedAt": firestore.SERVER_TIMESTAMP,
            },
        )
        transaction.set(
            db.collection(AUDIT_COLLECTION).document(),
            {
                "claimId": claim_id,
                "reportId": report_id,
                "actorUid": requester_uid,
                "action": "CLAIM_CANCELLED",
                "campusId": campus_id,
                "details": {},
                "createdAt": firestore.SERVER_TIMESTAMP,
            },
        )
        if not has_actionable:
            transaction.update(
                report_ref,
                {
                    "status": ReportStatus.OPEN.value,
                    "updatedAt": firestore.SERVER_TIMESTAMP,
                },
            )

    cancel_transaction(transaction)
    updated = claim_ref.get()
    return serialize_claim(updated.id, updated.to_dict())
