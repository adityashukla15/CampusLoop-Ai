"""Provide firestore pagination application functionality."""

from collections.abc import Callable
from typing import Any


class InvalidPaginationCursorError(ValueError):
    """Raised when a cursor is missing or outside the current query scope."""


def apply_document_id_cursor(
    query: Any,
    db: Any,
    collection_name: str,
    start_after: str | None,
    cursor_matches: Callable[[dict[str, Any]], bool],
    order_by_fields: tuple[tuple[str, Any], ...] = (),
) -> Any:
    """Apply a stable document-ID order and validate an optional cursor."""

    for field, direction in order_by_fields:
        query = query.order_by(field, direction=direction)
    query = query.order_by("__name__")
    if start_after is None:
        return query

    cursor = db.collection(collection_name).document(start_after).get()
    cursor_data = cursor.to_dict() if cursor.exists else None
    if cursor_data is None or not cursor_matches(cursor_data):
        raise InvalidPaginationCursorError(
            "Pagination cursor is invalid for this query."
        )

    return query.start_after(cursor)
