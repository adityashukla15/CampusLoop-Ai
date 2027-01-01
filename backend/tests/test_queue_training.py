"""Provide test queue training functionality and tests."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from app.modules.queues.training import (
    FEATURE_COLUMNS,
    prepare_training_dataset,
    train_wait_time_model,
)


BASE_TIME = datetime(2026, 1, 1, tzinfo=timezone.utc)


def make_entry(index, **overrides):
    """Perform the make entry operation."""
    joined_at = BASE_TIME + timedelta(hours=index)

    entry = {
        "status": "COMPLETED",
        "joinedAt": joined_at,
        "startedAt": joined_at + timedelta(minutes=10),
        "queueLoadAtJoin": index % 10,
        "estimatedServiceMinutesAtJoin": 5,
        "joinedHourUtc": joined_at.hour % 24,
        "joinedDayOfWeekUtc": joined_at.weekday(),
    }

    entry.update(overrides)
    return entry


def make_entries(count=30):
    """Perform the make entries operation."""
    return [make_entry(index) for index in range(count)]


def test_prepare_dataset_includes_valid_completed_entries():
    """Verify prepare dataset includes valid completed entries."""
    dataset = prepare_training_dataset(make_entries(3))

    assert len(dataset) == 3
    assert dataset[0]["actualWaitSeconds"] == 600
    assert dataset[0]["baselineWaitSeconds"] == 0


def test_prepare_dataset_excludes_non_completed_entries():
    """Verify prepare dataset excludes non completed entries."""
    entries = make_entries(2)
    entries[0]["status"] = "CANCELLED"

    dataset = prepare_training_dataset(entries)

    assert len(dataset) == 1


def test_prepare_dataset_excludes_legacy_entries():
    """Verify prepare dataset excludes legacy entries."""
    entry = make_entry(0)
    del entry["queueLoadAtJoin"]

    assert prepare_training_dataset([entry]) == []


def test_prepare_dataset_excludes_invalid_timestamps():
    """Verify prepare dataset excludes invalid timestamps."""
    entry = make_entry(0)
    entry["startedAt"] = entry["joinedAt"] - timedelta(minutes=1)

    assert prepare_training_dataset([entry]) == []


def test_prepare_dataset_excludes_invalid_features():
    """Verify prepare dataset excludes invalid features."""
    entry = make_entry(0)
    entry["joinedHourUtc"] = 24

    assert prepare_training_dataset([entry]) == []


def test_prepare_dataset_rejects_boolean_features():
    """Verify prepare dataset rejects boolean features."""
    entry = make_entry(0)
    entry["queueLoadAtJoin"] = True

    assert prepare_training_dataset([entry]) == []


def test_prepare_dataset_sorts_records_chronologically():
    """Verify prepare dataset sorts records chronologically."""
    entries = [
        make_entry(2),
        make_entry(0),
        make_entry(1),
    ]

    dataset = prepare_training_dataset(entries)

    assert [record["joined_at"] for record in dataset] == [
        BASE_TIME,
        BASE_TIME + timedelta(hours=1),
        BASE_TIME + timedelta(hours=2),
    ]


@patch("app.modules.queues.training.RandomForestRegressor")
@patch("app.modules.queues.training.get_firestore_client")
def test_training_stops_when_records_are_insufficient(
    mock_firestore,
    mock_model,
):
    """Verify training stops when records are insufficient."""
    snapshots = [
        MagicMock(to_dict=lambda entry=entry: entry) for entry in make_entries(29)
    ]

    entries_collection = MagicMock()
    entries_collection.where.return_value.stream.return_value = snapshots

    mock_firestore.return_value.collection.return_value = entries_collection

    result = train_wait_time_model("queue-123")

    assert result["status"] == "insufficient_data"
    assert result["valid_records"] == 29
    mock_model.assert_not_called()


@patch("app.modules.queues.training.evaluate_wait_time_model")
@patch("app.modules.queues.training.RandomForestRegressor")
@patch("app.modules.queues.training.get_firestore_client")
def test_training_uses_chronological_split(
    mock_firestore,
    mock_model_class,
    mock_evaluation,
):
    """Verify training uses chronological split."""
    entries = make_entries(30)

    snapshots = [
        MagicMock(to_dict=lambda entry=entry: entry) for entry in reversed(entries)
    ]

    collection = MagicMock()
    collection.where.return_value.stream.return_value = snapshots
    mock_firestore.return_value.collection.return_value = collection

    model = MagicMock()
    mock_model_class.return_value = model

    mock_evaluation.return_value = {
        "mae_seconds": 100.0,
        "rmse_seconds": 120.0,
        "r2_score": 0.8,
        "baseline_mae_seconds": 200.0,
        "approved": True,
    }

    result = train_wait_time_model("queue-123")

    assert result["status"] == "approved"
    assert result["training_records"] == 24
    assert result["testing_records"] == 6

    train_features = model.fit.call_args.args[0]
    test_features = mock_evaluation.call_args.kwargs["test_features"]

    assert train_features[0] == [0, 5, 0, 3]
    assert test_features[0] == [4, 5, 0, 4]


@patch("app.modules.queues.training.evaluate_wait_time_model")
@patch("app.modules.queues.training.RandomForestRegressor")
@patch("app.modules.queues.training.get_firestore_client")
def test_training_rejects_model_that_fails_evaluation(
    mock_firestore,
    mock_model_class,
    mock_evaluation,
):
    """Verify training rejects model that fails evaluation."""
    snapshots = [
        MagicMock(to_dict=lambda entry=entry: entry) for entry in make_entries(30)
    ]

    collection = MagicMock()
    collection.where.return_value.stream.return_value = snapshots
    mock_firestore.return_value.collection.return_value = collection

    mock_evaluation.return_value = {
        "mae_seconds": 300.0,
        "rmse_seconds": 350.0,
        "r2_score": -0.5,
        "baseline_mae_seconds": 200.0,
        "approved": False,
    }

    result = train_wait_time_model("queue-123")

    assert result["status"] == "rejected"
    assert result["model"] is None
