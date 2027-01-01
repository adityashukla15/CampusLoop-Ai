"""Provide test firestore pagination functionality and tests."""

from unittest.mock import MagicMock

import pytest

from app.core.firestore_pagination import (
    InvalidPaginationCursorError,
    apply_document_id_cursor,
)


def test_document_cursor_uses_stable_id_order_and_snapshot_cursor():
    """Verify document cursor uses stable id order and snapshot cursor."""
    db = MagicMock()
    query = MagicMock()
    cursor = MagicMock()
    cursor.exists = True
    cursor.to_dict.return_value = {"campusId": "campus-1"}
    db.collection.return_value.document.return_value.get.return_value = cursor
    query.order_by.return_value = query
    query.start_after.return_value = query

    result = apply_document_id_cursor(
        query,
        db,
        "queues",
        "queue-1",
        lambda data: data.get("campusId") == "campus-1",
    )

    assert result is query
    query.order_by.assert_called_once_with("__name__")
    query.start_after.assert_called_once_with(cursor)


@pytest.mark.parametrize(
    "exists,data",
    [
        (False, None),
        (True, {"campusId": "another-campus"}),
    ],
)
def test_document_cursor_rejects_missing_or_out_of_scope_documents(
    exists,
    data,
):
    """Verify document cursor rejects missing or out of scope documents."""
    db = MagicMock()
    query = MagicMock()
    cursor = MagicMock()
    cursor.exists = exists
    cursor.to_dict.return_value = data
    db.collection.return_value.document.return_value.get.return_value = cursor

    with pytest.raises(InvalidPaginationCursorError):
        apply_document_id_cursor(
            query,
            db,
            "queues",
            "queue-1",
            lambda value: value.get("campusId") == "campus-1",
        )

    query.start_after.assert_not_called()


def test_document_cursor_applies_required_filter_order_before_id():
    """Verify document cursor applies required filter order before id."""
    db = MagicMock()
    query = MagicMock()
    query.order_by.return_value = query

    result = apply_document_id_cursor(
        query,
        db,
        "reports",
        None,
        lambda _: True,
        order_by_fields=(("lostFoundDate", "ASCENDING"),),
    )

    assert result is query
    assert [call.args[0] for call in query.order_by.call_args_list] == [
        "lostFoundDate",
        "__name__",
    ]
