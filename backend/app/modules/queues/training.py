from datetime import datetime, timezone
from typing import Any

from sklearn.ensemble import RandomForestRegressor

from app.database.firestore import get_firestore_client
from app.modules.queues.evaluation import evaluate_wait_time_model


QUEUE_ENTRIES_COLLECTION = "queue_entries"

FEATURE_COLUMNS = [
    "queueLoadAtJoin",
    "estimatedServiceMinutesAtJoin",
    "joinedHourUtc",
    "joinedDayOfWeekUtc",
]

MINIMUM_TRAINING_RECORDS = 30
TEST_RATIO = 0.20


def _as_utc_datetime(value: Any) -> datetime | None:
    if not isinstance(value, datetime):
        return None

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


def prepare_training_dataset(
    entries: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Extract completed entries with valid join-time features and targets."""

    dataset = []

    for entry in entries:
        if entry.get("status") != "COMPLETED":
            continue

        joined_at = _as_utc_datetime(entry.get("joinedAt"))
        started_at = _as_utc_datetime(entry.get("startedAt"))

        if joined_at is None or started_at is None:
            continue

        if started_at < joined_at:
            continue

        feature_values = [
            entry.get("queueLoadAtJoin"),
            entry.get("estimatedServiceMinutesAtJoin"),
            entry.get("joinedHourUtc"),
            entry.get("joinedDayOfWeekUtc"),
        ]

        if any(
            isinstance(value, bool) or not isinstance(value, int)
            for value in feature_values
        ):
            continue

        queue_load, service_minutes, hour, weekday = feature_values

        if queue_load < 0 or service_minutes < 1:
            continue

        if not 0 <= hour <= 23 or not 0 <= weekday <= 6:
            continue

        wait_seconds = (started_at - joined_at).total_seconds()

        dataset.append({
            "joined_at": joined_at,
            "queueLoadAtJoin": queue_load,
            "estimatedServiceMinutesAtJoin": service_minutes,
            "joinedHourUtc": hour,
            "joinedDayOfWeekUtc": weekday,
            "actualWaitSeconds": wait_seconds,
            "baselineWaitSeconds": (
                queue_load * service_minutes * 60
            ),
        })

    return sorted(dataset, key=lambda record: record["joined_at"])


def train_wait_time_model(
    queue_id: str,
) -> dict[str, Any]:
    """Train and evaluate a queue wait-time model using historical records."""

    db = get_firestore_client()

    snapshots = (
        db.collection(QUEUE_ENTRIES_COLLECTION)
        .where("queueId", "==", queue_id)
        .stream()
    )

    entries = [
        snapshot.to_dict() or {}
        for snapshot in snapshots
    ]

    dataset = prepare_training_dataset(entries)

    total_records = len(dataset)

    if total_records < MINIMUM_TRAINING_RECORDS:
        return {
            "status": "insufficient_data",
            "queue_id": queue_id,
            "valid_records": total_records,
            "minimum_required": MINIMUM_TRAINING_RECORDS,
        }

    split_index = int(total_records * (1 - TEST_RATIO))

    if split_index < 2 or total_records - split_index < 2:
        return {
            "status": "insufficient_data",
            "queue_id": queue_id,
            "valid_records": total_records,
            "minimum_required": MINIMUM_TRAINING_RECORDS,
        }

    training_records = dataset[:split_index]
    testing_records = dataset[split_index:]

    train_features = [
        [record[column] for column in FEATURE_COLUMNS]
        for record in training_records
    ]

    test_features = [
        [record[column] for column in FEATURE_COLUMNS]
        for record in testing_records
    ]

    train_targets = [
        record["actualWaitSeconds"]
        for record in training_records
    ]

    test_targets = [
        record["actualWaitSeconds"]
        for record in testing_records
    ]

    baseline_predictions = [
        record["baselineWaitSeconds"]
        for record in testing_records
    ]

    model = RandomForestRegressor(
        n_estimators=200,
        max_depth=12,
        min_samples_leaf=2,
        random_state=42,
        n_jobs=-1,
    )

    model.fit(train_features, train_targets)

    evaluation = evaluate_wait_time_model(
        model=model,
        test_features=test_features,
        actual_wait_seconds=test_targets,
        baseline_predictions=baseline_predictions,
    )

    return {
        "status": (
            "approved" if evaluation["approved"] else "rejected"
        ),
        "queue_id": queue_id,
        "total_records": total_records,
        "training_records": len(training_records),
        "testing_records": len(testing_records),
        "evaluation": evaluation,
        "model": model if evaluation["approved"] else None,
    }
