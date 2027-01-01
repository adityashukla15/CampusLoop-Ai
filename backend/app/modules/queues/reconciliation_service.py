"""Provide reconciliation service application functionality."""

from typing import Any

from firebase_admin import firestore

from app.database.firestore import get_firestore_client
from app.modules.queues.entry_service import (
    QUEUE_COUNTERS_COLLECTION,
    QUEUE_ENTRIES_COLLECTION,
)
from app.modules.queues.service import QUEUES_COLLECTION


MAX_QUEUE_RECONCILIATION_ENTRIES = 5000
ACTIVE_QUEUE_STATUSES = {"WAITING", "SERVING"}
QUEUE_AUDIT_COLLECTION = "queue_audit_logs"


class QueueCounterReconciliationError(Exception):
    """Represent QueueCounterReconciliationError data and behavior."""

    pass


class QueueCounterReconciliationNotFoundError(QueueCounterReconciliationError):
    """Represent QueueCounterReconciliationNotFoundError data and behavior."""

    pass


class QueueCounterReconciliationPermissionError(QueueCounterReconciliationError):
    """Represent QueueCounterReconciliationPermissionError data and behavior."""

    pass


class QueueCounterReconciliationConflictError(QueueCounterReconciliationError):
    """Represent QueueCounterReconciliationConflictError data and behavior."""

    pass


def _non_negative_int(value: Any) -> int | None:
    """Perform the non negative int operation."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def reconcile_queue_counters(
    queue_id: str,
    campus_user: dict[str, Any],
    *,
    apply: bool = False,
) -> dict[str, Any]:
    """Report or explicitly repair the bounded counters for one queue."""

    profile = campus_user.get("profile") or {}
    if profile.get("role") != "ADMIN" or profile.get("status") != "ACTIVE":
        raise QueueCounterReconciliationPermissionError(
            "Only active administrators can reconcile queue counters."
        )

    actor_uid = (campus_user.get("firebase_user") or {}).get("uid")
    if not actor_uid:
        raise QueueCounterReconciliationPermissionError(
            "An authenticated administrator is required."
        )

    db = get_firestore_client()
    queue_ref = db.collection(QUEUES_COLLECTION).document(queue_id)
    counter_ref = db.collection(QUEUE_COUNTERS_COLLECTION).document(queue_id)
    queue_snapshot = queue_ref.get()
    if not queue_snapshot.exists:
        raise QueueCounterReconciliationNotFoundError("Queue does not exist.")

    counter_snapshot = counter_ref.get()
    counter_data = counter_snapshot.to_dict() if counter_snapshot.exists else {}
    stored_active_count = _non_negative_int(counter_data.get("activeCount"))
    stored_last_token_number = _non_negative_int(counter_data.get("lastTokenNumber"))

    entries = list(
        db.collection(QUEUE_ENTRIES_COLLECTION)
        .where("queueId", "==", queue_id)
        .limit(MAX_QUEUE_RECONCILIATION_ENTRIES + 1)
        .stream()
    )
    complete = len(entries) <= MAX_QUEUE_RECONCILIATION_ENTRIES
    inspected_entries = entries[:MAX_QUEUE_RECONCILIATION_ENTRIES]

    if complete:
        actual_active_count = sum(
            1
            for entry in inspected_entries
            if (entry.to_dict() or {}).get("status") in ACTIVE_QUEUE_STATUSES
        )
        tokens = [
            token
            for entry in inspected_entries
            if (token := _non_negative_int((entry.to_dict() or {}).get("tokenNumber")))
            is not None
        ]
        highest_token_number = max(tokens, default=0)
        needs_repair = (
            stored_active_count != actual_active_count
            or stored_last_token_number is None
            or stored_last_token_number < highest_token_number
        )
    else:
        actual_active_count = None
        highest_token_number = None
        needs_repair = None

    repaired = False
    if apply and complete and needs_repair:
        expected_update_time = (
            counter_snapshot.update_time if counter_snapshot.exists else None
        )
        audit_ref = db.collection(QUEUE_AUDIT_COLLECTION).document()

        @firestore.transactional
        def repair_transaction(transaction):
            """Perform the repair transaction operation."""
            current_counter = counter_ref.get(transaction=transaction)
            current_update_time = (
                current_counter.update_time if current_counter.exists else None
            )
            if (
                current_counter.exists != counter_snapshot.exists
                or current_update_time != expected_update_time
            ):
                raise QueueCounterReconciliationConflictError(
                    "Queue counter changed during reconciliation; rerun the report."
                )

            current_data = current_counter.to_dict() if current_counter.exists else {}
            current_active_count = _non_negative_int(current_data.get("activeCount"))
            current_last_token = _non_negative_int(current_data.get("lastTokenNumber"))
            if (
                current_active_count != stored_active_count
                or current_last_token != stored_last_token_number
            ):
                raise QueueCounterReconciliationConflictError(
                    "Queue counter changed during reconciliation; rerun the report."
                )

            repaired_last_token = max(
                current_last_token or 0,
                highest_token_number or 0,
            )
            updates = {
                "activeCount": actual_active_count,
                "lastTokenNumber": repaired_last_token,
                "updatedAt": firestore.SERVER_TIMESTAMP,
            }
            if current_counter.exists:
                transaction.update(counter_ref, updates)
            else:
                transaction.set(counter_ref, updates)

            transaction.set(
                audit_ref,
                {
                    "queueId": queue_id,
                    "actorUid": actor_uid,
                    "action": "QUEUE_COUNTERS_RECONCILED",
                    "details": {
                        "storedActiveCount": stored_active_count,
                        "actualActiveCount": actual_active_count,
                        "storedLastTokenNumber": stored_last_token_number,
                        "highestTokenNumber": highest_token_number,
                        "scannedEntries": len(inspected_entries),
                    },
                    "createdAt": firestore.SERVER_TIMESTAMP,
                },
            )

        repair_transaction(db.transaction())
        repaired = True

    return {
        "queue_id": queue_id,
        "stored_active_count": stored_active_count,
        "actual_active_count": actual_active_count,
        "stored_last_token_number": stored_last_token_number,
        "highest_token_number": highest_token_number,
        "scanned_entries": len(inspected_entries),
        "scan_limit": MAX_QUEUE_RECONCILIATION_ENTRIES,
        "complete": complete,
        "needs_repair": needs_repair,
        "repaired": repaired,
    }
