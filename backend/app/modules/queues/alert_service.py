import logging
from datetime import datetime, timezone
from typing import Any

from app.database.firestore import get_firestore_client
from app.modules.notifications.schemas import (
    NotificationCreate,
    NotificationType,
)
from app.modules.notifications.service import create_notification_safely
from app.modules.queues.alert_schemas import QueueAlertEvaluationResponse
from app.modules.queues.insights_service import get_queue_insights
from app.modules.queues.prediction_service import get_queue_status
from app.modules.queues.service import get_queue

logger = logging.getLogger(__name__)

QUEUE_ENTRIES_COLLECTION = "queue_entries"
QUEUE_COUNTERS_COLLECTION = "queue_counters"

DEFAULT_DELAY_THRESHOLD_MINUTES = 30
DEFAULT_OVERLOAD_THRESHOLD_PERCENT = 80


def evaluate_queue_alerts(
    queue_id: str,
    campus_id: str | None = None,
    delay_threshold_minutes: int = DEFAULT_DELAY_THRESHOLD_MINUTES,
    overload_threshold_percent: int = DEFAULT_OVERLOAD_THRESHOLD_PERCENT,
) -> QueueAlertEvaluationResponse:
    """Evaluate live queue conditions and notify its waiting students.

    Alert notifications are deduplicated per student, queue, alert type,
    and UTC calendar day.
    """

    if delay_threshold_minutes < 1:
        raise ValueError("Delay threshold must be at least 1 minute.")

    if not 1 <= overload_threshold_percent <= 100:
        raise ValueError("Overload threshold must be between 1 and 100.")

    queue = get_queue(queue_id)

    if queue is None:
        raise ValueError("Queue does not exist.")

    if campus_id is not None and queue["campus_id"] != campus_id:
        raise PermissionError("Queue belongs to another campus.")

    live_status = get_queue_status(
        queue_id=queue_id,
        campus_id=campus_id,
    )

    db = get_firestore_client()

    counter_snapshot = (
        db.collection(QUEUE_COUNTERS_COLLECTION)
        .document(queue_id)
        .get()
    )

    counter_data = (
        counter_snapshot.to_dict()
        if counter_snapshot.exists
        else {}
    )

    active_count = int(
        counter_data.get(
            "activeCount",
            live_status["waiting_count"],
        )
    )

    max_capacity = queue.get("max_capacity")
    estimated_wait = live_status["estimated_wait_minutes"]
    prediction_source = live_status["prediction_source"]
    waiting_count = live_status["waiting_count"]

    capacity_utilization = None

    if max_capacity is not None and max_capacity > 0:
        capacity_utilization = (
            active_count / max_capacity
        ) * 100

    triggered_alerts: list[tuple[NotificationType, str, str]] = []

    if estimated_wait >= delay_threshold_minutes:
        triggered_alerts.append(
            (
                NotificationType.QUEUE_DELAYED,
                "Queue delay alert",
                (
                    f"The estimated wait for {queue['name']} "
                    f"is now {estimated_wait} minutes."
                ),
            )
        )

    if (
        capacity_utilization is not None
        and capacity_utilization >= overload_threshold_percent
    ):
        triggered_alerts.append(
            (
                NotificationType.QUEUE_OVERLOADED,
                "Queue is nearing capacity",
                (
                    f"{queue['name']} is at "
                    f"{capacity_utilization:.0f}% of its capacity."
                ),
            )
        )

    waiting_entries = (
        db.collection(QUEUE_ENTRIES_COLLECTION)
        .where("queueId", "==", queue_id)
        .where("status", "==", "WAITING")
        .stream()
    )

    recipient_uids = {
        entry.to_dict().get("studentUid")
        for entry in waiting_entries
        if entry.to_dict().get("studentUid")
    }

    now = datetime.now(timezone.utc)
    utc_day = now.strftime("%Y-%m-%d")
    notifications_processed = 0

    for notification_type, title, body in triggered_alerts:
        for recipient_uid in recipient_uids:
            notification_data = NotificationCreate(
                user_id=recipient_uid,
                type=notification_type,
                title=title,
                body=body,
                event_key=(
                    f"queue-alert:{queue_id}:"
                    f"{notification_type.value}:{utc_day}"
                ),
                data={
                    "queue_id": queue_id,
                    "alert_type": notification_type.value,
                    "estimated_wait_minutes": estimated_wait,
                    "prediction_source": prediction_source.value,
                    "waiting_count": waiting_count,
                    "active_count": active_count,
                },
            )

            result = create_notification_safely(notification_data)

            if result is not None:
                notifications_processed += 1

    historical_average_wait = None
    historical_recommendations: list[str] = []

    try:
        historical_insights = get_queue_insights(
            queue_id=queue_id,
            campus_id=campus_id,
            days=7,
        )

        historical_average_wait = (
            historical_insights["average_wait_seconds"]
        )
        historical_recommendations = (
            historical_insights["recommendations"]
        )

    except Exception:
        logger.exception(
            "Historical insights unavailable during queue alert evaluation."
        )

    return QueueAlertEvaluationResponse(
        queue_id=queue_id,
        queue_name=queue["name"],
        evaluated_at=now,
        waiting_count=waiting_count,
        active_count=active_count,
        max_capacity=max_capacity,
        estimated_wait_minutes=estimated_wait,
        prediction_source=prediction_source,
        capacity_utilization_percent=capacity_utilization,
        triggered_alerts=[
            alert[0].value for alert in triggered_alerts
        ],
        recipients_targeted=len(recipient_uids),
        notifications_processed=notifications_processed,
        historical_average_wait_seconds=historical_average_wait,
        historical_recommendations=historical_recommendations,
    )
