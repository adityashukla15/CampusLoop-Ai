import pytest
from pydantic import ValidationError

from app.modules.queues.schemas import (
    QueueCreate,
    QueueUpdate,
)


def test_queue_create_valid_data():
    queue = QueueCreate(
        name=" Library Queue ",
        description="Library service counter",
        estimated_service_minutes=10,
        max_capacity=50,
    )

    assert queue.name == "Library Queue"
    assert queue.estimated_service_minutes == 10
    assert queue.max_capacity == 50


def test_queue_create_uses_defaults():
    queue = QueueCreate(name="Library")

    assert queue.estimated_service_minutes == 5
    assert queue.max_capacity is None
    assert queue.description is None


@pytest.mark.parametrize("name", ["", " ", "A"])
def test_queue_create_rejects_invalid_name(name):
    with pytest.raises(ValidationError):
        QueueCreate(name=name)


def test_queue_create_rejects_invalid_service_time():
    with pytest.raises(ValidationError):
        QueueCreate(name="Library", estimated_service_minutes=0)


def test_queue_create_rejects_invalid_capacity():
    with pytest.raises(ValidationError):
        QueueCreate(name="Library", max_capacity=501)


def test_queue_create_rejects_extra_fields():
    with pytest.raises(ValidationError):
        QueueCreate(name="Library", campus_id="campus-123")


def test_queue_update_accepts_valid_fields():
    queue = QueueUpdate(
        name=" Updated Library ",
        is_active=False,
        estimated_service_minutes=15,
    )

    assert queue.name == "Updated Library"
    assert queue.is_active is False
    assert queue.estimated_service_minutes == 15


def test_queue_update_rejects_empty_payload():
    with pytest.raises(ValidationError):
        QueueUpdate()


def test_queue_update_rejects_null_name():
    with pytest.raises(ValidationError):
        QueueUpdate(name=None)


def test_queue_update_allows_nullable_description_and_capacity():
    queue = QueueUpdate(
        description=None,
        max_capacity=None,
    )

    assert queue.description is None
    assert queue.max_capacity is None
