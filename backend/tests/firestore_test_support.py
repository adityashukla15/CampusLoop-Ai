"""Shared Firestore mock helpers for queue service tests."""

from contextlib import contextmanager
from unittest.mock import MagicMock, patch


def make_snapshot(exists=True, data=None, document_id=None):
    """Create a Firestore snapshot mock with controlled document data."""
    snapshot = MagicMock()
    snapshot.exists = exists
    if document_id is not None:
        snapshot.id = document_id
    snapshot.to_dict.return_value = data or {}
    return snapshot


def make_queue_entry_data(**overrides: object) -> dict[str, object]:
    """Create the shared identity fields for queue-entry test documents."""
    return {
        "queueId": "queue-123",
        "campusId": "campus-123",
        "studentUid": "student-123",
        **overrides,
    }


def make_firestore_collections(
    *collection_names: str,
) -> tuple[MagicMock, dict[str, MagicMock], dict[str, MagicMock]]:
    """Create linked collection and document-reference mocks for service tests."""
    db = MagicMock()
    collections = {name: MagicMock() for name in collection_names}
    references = {name: MagicMock() for name in collection_names}

    for name, collection in collections.items():
        collection.document.return_value = references[name]

    db.collection.side_effect = lambda name: collections[name]
    return db, collections, references


@contextmanager
def mock_queue_entry_service(db: MagicMock, now: object):
    """Patch the Firestore client and transaction hooks used by entry tests."""
    service = "app.modules.queues.entry_service"
    with (
        patch(f"{service}.get_firestore_client", return_value=db),
        patch(f"{service}.firestore.transactional", new=lambda function: function),
        patch(f"{service}.firestore.SERVER_TIMESTAMP", now),
    ):
        yield


@contextmanager
def mock_queue_firestore(patch_target, queue_data, entry_snapshots):
    """Patch a queue service with a Firestore-shaped mock client."""
    db = MagicMock()
    queue_collection = MagicMock()
    entries_collection = MagicMock()
    queue_ref = MagicMock()
    queue_collection.document.return_value = queue_ref
    queue_ref.get.return_value = make_snapshot(data=queue_data)
    entries_collection.where.return_value = entries_collection
    entries_collection.stream.return_value = entry_snapshots

    def get_collection(name):
        if name == "queues":
            return queue_collection
        if name == "queue_entries":
            return entries_collection
        raise ValueError(f"Unexpected collection: {name}")

    db.collection.side_effect = get_collection
    with patch(patch_target, return_value=db):
        yield db, queue_ref, entries_collection
