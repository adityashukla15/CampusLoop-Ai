"""Provide test offline migration export functionality and tests."""

import asyncio
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.migration import offline_export


def _write_export(path, documents, collection_counts=None, document_count=None):
    """Perform the write export operation."""
    observed = {}
    rows = []
    for collection, document_id, fields, update_time in documents:
        observed[collection] = observed.get(collection, 0) + 1
        row = {
            "record_type": "document",
            "collection": collection,
            "document_id": document_id,
            "fields": fields,
        }
        if update_time is not None:
            row["update_time"] = update_time
        rows.append(row)
    if collection_counts is not None:
        observed = collection_counts
    manifest = {
        "record_type": "manifest",
        "format": offline_export.EXPORT_FORMAT,
        "version": offline_export.EXPORT_VERSION,
        "complete": True,
        "document_count": len(documents) if document_count is None else document_count,
        "collection_counts": observed,
    }
    path.write_text(
        "\n".join(json.dumps(row, sort_keys=True) for row in [manifest, *rows]) + "\n",
        encoding="utf-8",
    )
    return path


def _complete_inventory_counts():
    """Perform the complete inventory counts operation."""
    counts = {
        aliases[0]: 0 for aliases in offline_export.importer.COLLECTION_ALIASES.values()
    }
    counts.update(
        {
            "eventRegistrations": 0,
            "campus_codes": 0,
            "queue_active_entries": 0,
        }
    )
    return counts


def test_jsonl_export_preserves_nested_identity_unknown_and_empty_collections(tmp_path):
    """Verify jsonl export preserves nested identity unknown and empty collections."""
    path = _write_export(
        tmp_path / "source.jsonl",
        [
            ("events", "event-1", {"title": "Synthetic event"}, None),
            (
                "events/event-1/registrations",
                "user-1",
                {"nested": {"flag": True}},
                "2026-02-01T10:00:00-05:00",
            ),
            ("new_collection", "doc-1", {"value": 4}, None),
        ],
        collection_counts={
            "events": 1,
            "events/event-1/registrations": 1,
            "new_collection": 1,
            "empty_collection": 0,
        },
    )

    export = offline_export.load_jsonl_export(path)
    event = export.firestore.collection("events").stream()[0]
    registration = event.collection("registrations").stream()[0]

    assert export.document_count == 3
    assert registration.id == "user-1"
    assert registration.to_dict() == {"nested": {"flag": True}}
    assert registration.update_time == datetime(2026, 2, 1, 15, tzinfo=timezone.utc)
    assert export.firestore.collection_counts["empty_collection"] == 0
    assert export.firestore.collection_counts["new_collection"] == 1
    assert len(export.source_sha256) == 64
    assert export.source_file_size_bytes == (tmp_path / "source.jsonl").stat().st_size


def test_jsonl_allows_duplicate_document_ids_in_distinct_collection_scopes(tmp_path):
    """Verify jsonl allows duplicate document ids in distinct collection scopes."""
    path = _write_export(
        tmp_path / "scoped-ids.jsonl",
        [
            ("users", "same-id", {"role": "STUDENT"}, None),
            ("campuses", "same-id", {"name": "Synthetic"}, None),
        ],
    )

    export = offline_export.load_jsonl_export(path)

    assert export.document_count == 2


@pytest.mark.parametrize(
    ("documents", "counts", "expected_code"),
    [
        (
            [("users", "same", {"role": "STUDENT"}, None)] * 2,
            {"users": 2},
            "DUPLICATE_SOURCE_IDENTITY",
        ),
        (
            [
                ("queue_entries", "same", {}, None),
                ("queueEntries", "same", {}, None),
            ],
            {"queue_entries": 1, "queueEntries": 1},
            "AMBIGUOUS_ALIAS_SOURCE_IDENTITY",
        ),
        (
            [("users", "one", {}, None)],
            {"users": 2},
            "INCOMPLETE_EXPORT_COLLECTION_COUNTS",
        ),
        (
            [("events/missing/registrations", "user", {}, None)],
            {"events/missing/registrations": 1},
            "NESTED_COLLECTION_PARENT_MISSING",
        ),
        (
            [("eventRegistrations", "user", {}, None)],
            {"eventRegistrations": 1},
            "FLAT_EVENT_REGISTRATIONS_UNSUPPORTED",
        ),
    ],
)
def test_jsonl_export_rejects_duplicate_incomplete_and_orphan_records(
    tmp_path, documents, counts, expected_code
):
    """Verify jsonl export rejects duplicate incomplete and orphan records."""
    path = _write_export(tmp_path / "invalid.jsonl", documents, counts)

    with pytest.raises(offline_export.OfflineExportError) as error:
        offline_export.load_jsonl_export(path)

    assert error.value.code == expected_code
    assert (
        error.value.line is not None
        or expected_code == "INCOMPLETE_EXPORT_COLLECTION_COUNTS"
    )


def test_jsonl_export_rejects_malformed_rows_and_duplicate_json_keys(tmp_path):
    """Verify jsonl export rejects malformed rows and duplicate json keys."""
    duplicate_key_path = tmp_path / "duplicate-key.jsonl"
    duplicate_key_path.write_text(
        '{"record_type":"manifest","record_type":"document"}\n',
        encoding="utf-8",
    )
    with pytest.raises(offline_export.OfflineExportError) as duplicate_error:
        offline_export.load_jsonl_export(duplicate_key_path)
    assert duplicate_error.value.code == "DUPLICATE_JSON_OBJECT_KEY"

    malformed_path = tmp_path / "malformed.jsonl"
    malformed_path.write_text('{"not":"a manifest"}\n', encoding="utf-8")
    with pytest.raises(offline_export.OfflineExportError) as malformed_error:
        offline_export.load_jsonl_export(malformed_path)
    assert malformed_error.value.code == "MANIFEST_REQUIRED_AS_FIRST_ROW"

    nonfinite_path = tmp_path / "nonfinite.jsonl"
    manifest = {
        "record_type": "manifest",
        "format": offline_export.EXPORT_FORMAT,
        "version": offline_export.EXPORT_VERSION,
        "complete": True,
        "document_count": 1,
        "collection_counts": {"users": 1},
    }
    nonfinite_path.write_text(
        json.dumps(manifest)
        + "\n"
        + (
            '{"record_type":"document","collection":"users",'
            '"document_id":"one","fields":{"bad":1e999}}\n'
        ),
        encoding="utf-8",
    )
    with pytest.raises(offline_export.OfflineExportError) as nonfinite_error:
        offline_export.load_jsonl_export(nonfinite_path)
    assert nonfinite_error.value.code == "INVALID_JSON_NUMBER"


@pytest.mark.parametrize(
    ("fields", "expected_code"),
    [
        ({"createdAt": "not-a-timestamp"}, "INVALID_TIMESTAMP_FIELD"),
        ({"createdAt": 123}, "TIMESTAMP_FIELD_MUST_BE_ISO8601"),
        ({"timestamp": 123}, "TIMESTAMP_FIELD_MUST_BE_ISO8601"),
        (
            {"profile": {"$firestoreType": "DocumentReference", "path": "users/u1"}},
            "UNSUPPORTED_FIRESTORE_VALUE_TYPE",
        ),
    ],
)
def test_jsonl_export_rejects_invalid_timestamp_and_firestore_type_values(
    tmp_path, fields, expected_code
):
    """Verify jsonl export rejects invalid timestamp and firestore type values."""
    path = _write_export(
        tmp_path / "invalid-value.jsonl", [("users", "u1", fields, None)]
    )

    with pytest.raises(offline_export.OfflineExportError) as error:
        offline_export.load_jsonl_export(path)

    assert error.value.code == expected_code


def test_jsonl_export_rejects_non_file_input_and_truncated_utf8(tmp_path):
    """Verify jsonl export rejects non file input and truncated utf8."""
    with pytest.raises(offline_export.OfflineExportError) as directory_error:
        offline_export.load_jsonl_export(tmp_path)
    assert directory_error.value.code == "EXPORT_PATH_MUST_BE_A_REGULAR_FILE"

    invalid_utf8 = tmp_path / "invalid-utf8.jsonl"
    invalid_utf8.write_bytes(b"\xff")
    with pytest.raises(offline_export.OfflineExportError) as utf8_error:
        offline_export.load_jsonl_export(invalid_utf8)
    assert utf8_error.value.code == "INVALID_UTF8_EXPORT"


def test_jsonl_export_rejects_truncated_document_row(tmp_path):
    """Verify jsonl export rejects truncated document row."""
    path = tmp_path / "truncated.jsonl"
    manifest = {
        "record_type": "manifest",
        "format": offline_export.EXPORT_FORMAT,
        "version": offline_export.EXPORT_VERSION,
        "complete": True,
        "document_count": 1,
        "collection_counts": {"users": 1},
    }
    path.write_text(
        json.dumps(manifest)
        + "\n"
        + '{"record_type":"document","collection":"users","document_id":"u1","fields":',
        encoding="utf-8",
    )

    with pytest.raises(offline_export.OfflineExportError) as error:
        offline_export.load_jsonl_export(path)

    assert error.value.code == "MALFORMED_JSON"


def test_jsonl_export_rejects_missing_parent_for_empty_nested_inventory(tmp_path):
    """Verify jsonl export rejects missing parent for empty nested inventory."""
    path = _write_export(
        tmp_path / "orphan-inventory.jsonl",
        [],
        collection_counts={"events/missing/registrations": 0},
    )

    with pytest.raises(offline_export.OfflineExportError) as error:
        offline_export.load_jsonl_export(path)

    assert error.value.code == "NESTED_COLLECTION_PARENT_MISSING"


def test_validation_report_hashes_source_and_flags_inventory_gaps(tmp_path):
    """Verify validation report hashes source and flags inventory gaps."""
    path = _write_export(
        tmp_path / "inventory.jsonl",
        [
            (
                "unrecognized_collection",
                "private-document-id",
                {"value": "private"},
                None,
            )
        ],
        collection_counts={
            **_complete_inventory_counts(),
            "unrecognized_collection": 1,
        },
    )
    export = offline_export.load_jsonl_export(path)

    report = offline_export.validation_report(export)

    assert report["status"] == "VALID_WITH_REVIEW_ITEMS"
    assert report["ready_for_reconciliation"] is False
    assert report["missing_inventory_entries"] == []
    assert report["source_sha256"] == export.source_sha256
    assert any(
        item["collection"] == "unrecognized_collection"
        and item["classification"] == "UNSUPPORTED"
        for item in report["collection_inventory"]
    )
    unsupported = next(
        item
        for item in report["discrepancies"]
        if item["category"] == "UNSUPPORTED_COLLECTION"
    )
    assert unsupported["intentional"] is False
    assert unsupported["manual_intervention_required"] is True
    assert unsupported["expected_value"] == "[redacted]"
    assert unsupported["actual_value"] is None
    assert "private-document-id" not in json.dumps(report)
    assert '"private"' not in json.dumps(report)


def test_validation_report_is_ready_only_with_complete_mapped_inventory(tmp_path):
    """Verify validation report is ready only with complete mapped inventory."""
    collection_counts = _complete_inventory_counts()
    collection_counts["users"] = 1
    path = _write_export(
        tmp_path / "complete-inventory.jsonl",
        [("users", "u1", {"role": "STUDENT"}, None)],
        collection_counts=collection_counts,
    )

    report = offline_export.validation_report(offline_export.load_jsonl_export(path))

    assert report["status"] == "VALID"
    assert report["ready_for_reconciliation"] is True
    assert not report["unsupported_collections"]


def test_validation_report_requires_zero_counts_for_missing_known_collections(tmp_path):
    """Verify validation report requires zero counts for missing known collections."""
    path = _write_export(
        tmp_path / "incomplete-inventory.jsonl",
        [],
        collection_counts={"users": 0},
    )

    report = offline_export.validation_report(offline_export.load_jsonl_export(path))

    assert "events" in report["missing_inventory_entries"]
    assert "queue_entries" in report["missing_inventory_entries"]
    assert report["ready_for_reconciliation"] is False
    inventory_gap = next(
        item
        for item in report["discrepancies"]
        if item["category"] == "MISSING_COLLECTION_INVENTORY_ENTRY"
    )
    assert inventory_gap["field_path"] == "$collection_inventory"
    assert inventory_gap["manual_intervention_required"] is True


def test_value_comparison_normalizes_timestamps_and_signed_urls():
    """Verify value comparison normalizes timestamps and signed urls."""
    expected, actual, transforms = offline_export._normalized_pair(
        "lost_found_images",
        "url",
        "source_url",
        "https://images.example.test/a.png?signature=synthetic#preview",
        "https://images.example.test/a.png",
    )
    assert expected == actual
    assert transforms == ["IMAGE_URL_QUERY_AND_FRAGMENT_REMOVED"]

    expected, actual, transforms = offline_export._normalized_pair(
        "events",
        "startsAt",
        "starts_at",
        "2026-03-04T10:00:00-05:00",
        datetime(2026, 3, 4, 15, tzinfo=timezone.utc),
    )
    assert expected == actual
    assert transforms == ["TIMESTAMP_NORMALIZED_TO_UTC"]


def test_sensitive_values_are_redacted_from_mismatch_values():
    """Verify sensitive values are redacted from mismatch values."""
    assert offline_export._display_value("passwordHash", "private-hash") == "[redacted]"
    assert offline_export._display_value("deviceToken", "private-token") == "[redacted]"
    assert offline_export._display_value("email", "person@example.test") == "[redacted]"
    assert offline_export._display_value("unknownField", "ALICE") == "[redacted]"
    assert offline_export._display_value("status", "PROCESSING") == "PROCESSING"
    assert (
        offline_export.TRANSFORMATION_POLICY["AUTH_PASSWORD_RECOVERY_REQUIRED"][
            "status"
        ]
        == "user_action_required"
    )


def test_offline_cli_branch_never_requests_a_firestore_client(monkeypatch, tmp_path):
    """Verify offline cli branch never requests a firestore client."""
    from scripts import migrate_firestore_to_postgres as cli

    factory_calls = []

    class SessionContext:
        """Represent SessionContext data and behavior."""

        async def __aenter__(self):
            return object()

        async def __aexit__(self, *_args):
            return None

    monkeypatch.setattr(
        cli,
        "settings",
        SimpleNamespace(
            APP_ENV="testing",
            get_database_url=lambda: "postgresql+asyncpg://localhost/campusloop_test",
        ),
    )
    monkeypatch.setattr(
        cli,
        "get_async_session_factory",
        lambda _url: factory_calls.append(_url) or SessionContext,
    )
    inventory = {
        aliases[0]: 0 for aliases in offline_export.importer.COLLECTION_ALIASES.values()
    }
    inventory.update(
        {
            "eventRegistrations": 0,
            "campus_codes": 0,
            "queue_active_entries": 0,
        }
    )
    monkeypatch.setattr(
        cli,
        "load_jsonl_export",
        lambda _path: offline_export.OfflineExport(
            offline_export.OfflineFirestore({}, inventory), 0
        ),
    )

    async def reconcile(_session, _export):
        """Perform the reconcile operation."""
        return {"field_mismatches": []}

    monkeypatch.setattr(cli, "reconcile_jsonl_export", reconcile)
    monkeypatch.setattr(
        cli,
        "_get_firestore_client",
        lambda: (_ for _ in ()).throw(AssertionError("Firebase must not be accessed")),
    )

    result = asyncio.run(cli.run(False, reconcile_export=str(tmp_path / "input.jsonl")))

    assert result["mode"] == "offline-export-reconcile"
    assert result["executed"] is False
    assert result["validation"]["ready_for_reconciliation"] is True
    assert len(factory_calls) == 1

    factory_calls.clear()
    validation = asyncio.run(
        cli.run(False, validate_export=str(tmp_path / "input.jsonl"))
    )
    assert validation["mode"] == "offline-export-validation"
    assert validation["validation"]["origin_and_sanitization_verified"] is False
    assert not factory_calls
