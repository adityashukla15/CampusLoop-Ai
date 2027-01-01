"""Provide test lost found service functionality and tests."""

from datetime import date, datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from app.modules.lost_found.service import (
    ClaimSelfReviewError,
    ClaimDuplicateError,
    ClaimPermissionError,
    ClaimStateError,
    ReportCampusMismatchError,
    ReportNotFoundError,
    ReportStateError,
    cancel_claim,
    close_report,
    create_report,
    get_claim,
    get_report,
    list_claims,
    iter_matching_reports,
    review_claim,
    submit_claim,
    update_report,
)


NOW = datetime.now(timezone.utc)


def snapshot(exists=True, data=None, report_id="report"):
    """Perform the snapshot operation."""
    item = MagicMock()
    item.exists = exists
    item.id = report_id
    item.to_dict.return_value = data or {}
    return item


class TransactionSnapshot:
    """Represent TransactionSnapshot data and behavior."""

    def __init__(self, ref, exists=True):
        self.reference = ref
        self.id = ref.id
        self.exists = exists

    def to_dict(self):
        """Perform the to dict operation."""
        return dict(self.reference.data)


class TransactionRef:
    """Represent TransactionRef data and behavior."""

    def __init__(self, db, collection, document_id, data=None):
        self.db = db
        self.collection = collection
        self.id = document_id
        self.data = dict(data or {})

    def get(self, transaction=None):
        """Return the requested value."""
        if transaction:
            if transaction.has_written:
                raise AssertionError("Transaction read occurred after a write.")
            transaction.events.append("read")
        return TransactionSnapshot(self, bool(self.data))


class TransactionQuery:
    """Represent TransactionQuery data and behavior."""

    def __init__(self, db, collection):
        self.db = db
        self.collection = collection
        self.filters = []
        self.result_limit = None

    def where(self, field, operator, value):
        """Perform the where operation."""
        self.filters.append((field, operator, value))
        return self

    def limit(self, count):
        """Perform the limit operation."""
        self.result_limit = count
        return self

    def stream(self, transaction=None):
        """Perform the stream operation."""
        if transaction:
            if transaction.has_written:
                raise AssertionError("Transaction query occurred after a write.")
            transaction.events.append("query")
        rows = list(self.db.rows.get(self.collection, []))
        for field, operator, expected in self.filters:
            if operator == "==":
                rows = [row for row in rows if row.data.get(field) == expected]
            elif operator == "in":
                rows = [row for row in rows if row.data.get(field) in expected]
        rows = rows[: self.result_limit]
        return [TransactionSnapshot(row) for row in rows]


class TransactionCollection:
    """Represent TransactionCollection data and behavior."""

    def __init__(self, db, name):
        self.db = db
        self.name = name

    def document(self, document_id=None):
        """Perform the document operation."""
        if document_id is None:
            document_id = f"generated-{len(self.db.refs)}"
        key = (self.name, document_id)
        if key not in self.db.refs:
            self.db.refs[key] = TransactionRef(self.db, self.name, document_id)
        return self.db.refs[key]

    def where(self, field, operator, value):
        """Perform the where operation."""
        return TransactionQuery(self.db, self.name).where(field, operator, value)


class FakeTransaction:
    """Represent FakeTransaction data and behavior."""

    def __init__(self):
        self.events = []
        self.writes = []
        self.has_written = False

    def _write(self, operation, ref, data):
        """Perform the write operation."""
        self.has_written = True
        self.events.append("write")
        self.writes.append((operation, ref, data))

    def update(self, ref, data):
        """Update the requested value."""
        self._write("update", ref, data)

    def set(self, ref, data):
        """Perform the set operation."""
        self._write("set", ref, data)


class FakeTransactionDatabase:
    """Represent FakeTransactionDatabase data and behavior."""

    def __init__(self, refs, rows=None, retry_count=1):
        self.refs = {(ref.collection, ref.id): ref for ref in refs}
        self.rows = rows or {}
        self.retry_count = retry_count
        self.transactions = []

    def collection(self, name):
        """Perform the collection operation."""
        return TransactionCollection(self, name)

    def transaction(self):
        """Perform the transaction operation."""
        transaction = FakeTransaction()
        self.transactions.append(transaction)
        return transaction


def transactional_identity(function):
    """Perform the transactional identity operation."""
    return function


def make_claim_db(claim_data, report_data, competitor_data=(), retry_count=1):
    """Perform the make claim db operation."""
    claim_data = {
        "message": "Test claim",
        "evidence": {},
        "reviewerUid": None,
        "reviewNote": None,
        "reviewedAt": None,
        "createdAt": NOW,
        "updatedAt": NOW,
        **claim_data,
    }
    claim = TransactionRef(None, "lost_found_claims", "claim", claim_data)
    report = TransactionRef(
        None, "lost_found_reports", claim_data["reportId"], report_data
    )
    competitors = [
        TransactionRef(None, "lost_found_claims", claim_id, data)
        for claim_id, data in competitor_data
    ]
    all_refs = [claim, report, *competitors]
    db = FakeTransactionDatabase(
        all_refs,
        rows={"lost_found_claims": [claim, *competitors]},
        retry_count=retry_count,
    )
    for ref in all_refs:
        ref.db = db
    return db, claim, report, competitors


def test_get_report_rejects_cross_campus():
    """Verify get report rejects cross campus."""
    db = MagicMock()
    db.collection.return_value.document.return_value.get.return_value = snapshot(
        data={
            "reporterUid": "user",
            "campusId": "other",
            "reportType": "LOST",
            "itemTitle": "Bag",
            "description": "Bag",
            "category": "BAGS",
            "location": "Library",
            "lostFoundDate": "2026-11-01",
            "status": "OPEN",
            "createdAt": NOW,
            "updatedAt": NOW,
        }
    )
    with patch("app.modules.lost_found.service.get_firestore_client", return_value=db):
        with pytest.raises(ReportCampusMismatchError):
            get_report("report", "campus")


class ClaimListQuery:
    """Represent ClaimListQuery data and behavior."""

    def __init__(self, rows):
        self.rows = rows
        self.filters = []
        self.result_limit = None

    def where(self, field, operator, value):
        """Perform the where operation."""
        self.filters.append((field, operator, value))
        return self

    def order_by(self, field, direction=None):
        """Perform the order by operation."""
        return self

    def limit(self, count):
        """Perform the limit operation."""
        self.result_limit = count
        return self

    def start_after(self, cursor):
        """Perform the start after operation."""
        return self

    def stream(self):
        """Perform the stream operation."""
        rows = [
            row
            for row in self.rows
            if all(
                row.to_dict().get(field) == value for field, _, value in self.filters
            )
        ]
        return rows[: self.result_limit]


class ClaimListCollection:
    """Represent ClaimListCollection data and behavior."""

    def __init__(self, rows):
        self.rows = rows
        self.query = None

    def where(self, field, operator, value):
        """Perform the where operation."""
        if self.query is None:
            self.query = ClaimListQuery(self.rows)
        return self.query.where(field, operator, value)


def claim_listing_db(report_data, claim_rows):
    """Perform the claim listing db operation."""
    db = MagicMock()
    report_ref = MagicMock()
    report_ref.get.return_value = snapshot(
        exists=report_data is not None, data=report_data
    )
    report_collection = MagicMock()
    report_collection.document.return_value = report_ref
    claims_collection = ClaimListCollection(claim_rows)
    db.collection.side_effect = lambda name: (
        report_collection if name == "lost_found_reports" else claims_collection
    )
    return db, claims_collection


def claim_row(claim_id, claimant_uid, evidence):
    """Perform the claim row operation."""
    return snapshot(
        data={
            "reportId": "report",
            "claimantUid": claimant_uid,
            "campusId": "campus",
            "message": f"Claim from {claimant_uid}",
            "evidence": evidence,
            "status": "PENDING",
            "createdAt": NOW,
            "updatedAt": NOW,
        },
        report_id=claim_id,
    )


@pytest.mark.parametrize("role", ["STAFF", "ADMIN"])
def test_list_claims_staff_and_admin_see_all(role):
    """Verify list claims staff and admin see all."""
    rows = [
        claim_row("claim-1", "claimant-1", {"detail": "first"}),
        claim_row("claim-2", "claimant-2", {"detail": "second"}),
    ]
    db, query_collection = claim_listing_db(
        {"campusId": "campus", "reporterUid": "owner"},
        rows,
    )
    with patch("app.modules.lost_found.service.get_firestore_client", return_value=db):
        results = list_claims("report", "campus", "moderator", role)

    assert {item["id"] for item in results} == {"claim-1", "claim-2"}
    assert ("claimantUid", "==", "moderator") not in query_collection.query.filters


def test_list_claims_report_owner_sees_all():
    """Verify list claims report owner sees all."""
    rows = [
        claim_row("claim-1", "claimant-1", {"detail": "first"}),
        claim_row("claim-2", "claimant-2", {"detail": "second"}),
    ]
    db, query_collection = claim_listing_db(
        {"campusId": "campus", "reporterUid": "owner"},
        rows,
    )
    with patch("app.modules.lost_found.service.get_firestore_client", return_value=db):
        results = list_claims("report", "campus", "owner", "STUDENT")

    assert len(results) == 2
    assert ("claimantUid", "==", "owner") not in query_collection.query.filters


def test_list_claims_claimant_query_only_returns_own_claim_and_evidence():
    """Verify list claims claimant query only returns own claim and evidence."""
    rows = [
        claim_row("own-claim", "claimant", {"my_evidence": "receipt"}),
        claim_row("other-claim", "someone-else", {"private_evidence": "serial"}),
    ]
    db, query_collection = claim_listing_db(
        {"campusId": "campus", "reporterUid": "owner"},
        rows,
    )
    with patch("app.modules.lost_found.service.get_firestore_client", return_value=db):
        results = list_claims("report", "campus", "claimant", "STUDENT")

    assert [item["id"] for item in results] == ["own-claim"]
    assert results[0]["evidence"] == {"my_evidence": "receipt"}
    assert "private_evidence" not in repr(results)
    assert query_collection.query.filters == [
        ("reportId", "==", "report"),
        ("campusId", "==", "campus"),
        ("claimantUid", "==", "claimant"),
    ]


def test_list_claims_non_claimant_is_forbidden():
    """Verify list claims non claimant is forbidden."""
    rows = [claim_row("claim-1", "claimant", {"detail": "private"})]
    db, query_collection = claim_listing_db(
        {"campusId": "campus", "reporterUid": "owner"},
        rows,
    )
    with patch("app.modules.lost_found.service.get_firestore_client", return_value=db):
        with pytest.raises(ClaimPermissionError):
            list_claims("report", "campus", "outsider", "FACULTY")

    assert ("claimantUid", "==", "outsider") in query_collection.query.filters


def test_list_claims_rejects_cross_campus():
    """Verify list claims rejects cross campus."""
    db, _ = claim_listing_db(
        {"campusId": "another-campus", "reporterUid": "owner"},
        [],
    )
    with patch("app.modules.lost_found.service.get_firestore_client", return_value=db):
        with pytest.raises(ReportCampusMismatchError):
            list_claims("report", "campus", "owner", "STUDENT")


def test_list_claims_rejects_missing_report():
    """Verify list claims rejects missing report."""
    db, _ = claim_listing_db(None, [])
    with patch("app.modules.lost_found.service.get_firestore_client", return_value=db):
        with pytest.raises(ReportNotFoundError):
            list_claims("missing", "campus", "owner", "STUDENT")


def test_get_claim_hides_orphaned_claim_when_report_is_missing():
    """Verify get claim hides orphaned claim when report is missing."""
    db = MagicMock()
    claim_ref = MagicMock()
    claim_ref.get.return_value = snapshot(
        data={
            "reportId": "missing-report",
            "claimantUid": "claimant",
            "campusId": "campus",
            "message": "My item",
            "evidence": {"private": "evidence"},
            "status": "PENDING",
            "createdAt": NOW,
            "updatedAt": NOW,
        },
        report_id="claim",
    )
    report_ref = MagicMock()
    report_ref.get.return_value = snapshot(exists=False)
    db.collection.side_effect = lambda name: (
        MagicMock(document=MagicMock(return_value=claim_ref))
        if name == "lost_found_claims"
        else MagicMock(document=MagicMock(return_value=report_ref))
    )

    with patch("app.modules.lost_found.service.get_firestore_client", return_value=db):
        assert get_claim("claim", "campus", "claimant", "STUDENT") is None


def test_get_claim_rejects_claim_with_cross_campus_report():
    """Verify get claim rejects claim with cross campus report."""
    db = MagicMock()
    claim_ref = MagicMock()
    claim_ref.get.return_value = snapshot(
        data={
            "reportId": "report",
            "claimantUid": "claimant",
            "campusId": "campus",
            "message": "My item",
            "evidence": {"private": "evidence"},
            "status": "PENDING",
            "createdAt": NOW,
            "updatedAt": NOW,
        },
        report_id="claim",
    )
    report_ref = MagicMock()
    report_ref.get.return_value = snapshot(data={"campusId": "another-campus"})
    db.collection.side_effect = lambda name: (
        MagicMock(document=MagicMock(return_value=claim_ref))
        if name == "lost_found_claims"
        else MagicMock(document=MagicMock(return_value=report_ref))
    )

    with (
        patch("app.modules.lost_found.service.get_firestore_client", return_value=db),
        pytest.raises(ReportCampusMismatchError),
    ):
        get_claim("claim", "campus", "claimant", "STUDENT")


@pytest.mark.parametrize("terminal_status", ["CLOSED", "RESOLVED", "MATCHED"])
def test_submit_claim_rejects_terminal_report(terminal_status):
    """Verify submit claim rejects terminal report."""
    db = MagicMock()
    report_ref = MagicMock()
    report_ref.get.return_value = snapshot(
        data={
            "campusId": "campus",
            "reporterUid": "owner",
            "status": terminal_status,
        }
    )
    db.collection.return_value.document.return_value = report_ref
    with patch("app.modules.lost_found.service.get_firestore_client", return_value=db):
        with pytest.raises(ReportStateError):
            submit_claim(
                "report",
                "claimant",
                "campus",
                {"message": "This is mine", "evidence": {}},
            )


def test_submit_claim_queries_only_bounded_actionable_duplicates():
    """Verify submit claim queries only bounded actionable duplicates."""
    db, _, _, _ = make_claim_db(
        {
            "campusId": "campus",
            "claimantUid": "claimant",
            "reportId": "report",
            "status": "DISPUTED",
        },
        {"campusId": "campus", "reporterUid": "owner", "status": "OPEN"},
    )
    with (
        patch("app.modules.lost_found.service.get_firestore_client", return_value=db),
        patch(
            "app.modules.lost_found.service.firestore.transactional",
            new=transactional_identity,
        ),
        pytest.raises(ClaimDuplicateError),
    ):
        submit_claim(
            "report",
            "claimant",
            "campus",
            {"message": "This is mine", "evidence": {}},
        )

    assert db.transactions[0].events == ["read", "query"]
    assert db.transactions[0].writes == []


def test_claim_self_review_rejected():
    """Verify claim self review rejected."""
    db = MagicMock()
    claim_ref = MagicMock()
    claim_ref.get.return_value = snapshot(
        data={
            "campusId": "campus",
            "claimantUid": "claimant",
            "status": "PENDING",
        }
    )
    db.collection.return_value.document.return_value = claim_ref
    with patch("app.modules.lost_found.service.get_firestore_client", return_value=db):
        with pytest.raises(ClaimSelfReviewError):
            review_claim(
                "claim",
                "claimant",
                "STAFF",
                "campus",
                {"decision": "APPROVED", "review_note": None},
            )


def test_review_rejects_matched_report_without_writes():
    """Verify review rejects matched report without writes."""
    db, _, _, _ = make_claim_db(
        {
            "campusId": "campus",
            "claimantUid": "claimant",
            "reportId": "report",
            "status": "PENDING",
        },
        {"campusId": "campus", "status": "MATCHED"},
    )
    with (
        patch("app.modules.lost_found.service.get_firestore_client", return_value=db),
        patch(
            "app.modules.lost_found.service.firestore.transactional",
            new=transactional_identity,
        ),
        pytest.raises(ReportStateError),
    ):
        review_claim("claim", "reviewer", "STAFF", "campus", {"decision": "APPROVED"})

    assert db.transactions[0].writes == []


def test_review_transaction_reads_and_queries_before_writes():
    """Verify review transaction reads and queries before writes."""
    db, _, _, _ = make_claim_db(
        {
            "campusId": "campus",
            "claimantUid": "claimant",
            "reportId": "report",
            "status": "PENDING",
        },
        {"campusId": "campus", "status": "CLAIM_PENDING"},
        [
            (
                "other",
                {
                    "campusId": "campus",
                    "claimantUid": "other-user",
                    "reportId": "report",
                    "status": "PENDING",
                },
            )
        ],
    )
    with (
        patch("app.modules.lost_found.service.get_firestore_client", return_value=db),
        patch(
            "app.modules.lost_found.service.firestore.transactional",
            new=transactional_identity,
        ),
    ):
        review_claim("claim", "reviewer", "STAFF", "campus", {"decision": "APPROVED"})

    events = db.transactions[0].events
    first_write = events.index("write")
    assert events[:first_write] == ["read", "read", "query"]
    assert all(event == "write" for event in events[first_write:])


def test_approval_rejects_all_competing_actionable_claims():
    """Verify approval rejects all competing actionable claims."""
    db, _, _, competitors = make_claim_db(
        {
            "campusId": "campus",
            "claimantUid": "claimant",
            "reportId": "report",
            "status": "PENDING",
        },
        {"campusId": "campus", "status": "CLAIM_PENDING"},
        [
            (
                "other-pending",
                {
                    "campusId": "campus",
                    "claimantUid": "pending-user",
                    "reportId": "report",
                    "status": "PENDING",
                },
            ),
            (
                "other-disputed",
                {
                    "campusId": "campus",
                    "claimantUid": "disputed-user",
                    "reportId": "report",
                    "status": "DISPUTED",
                },
            ),
            (
                "already-rejected",
                {
                    "campusId": "campus",
                    "claimantUid": "rejected-user",
                    "reportId": "report",
                    "status": "REJECTED",
                },
            ),
        ],
    )
    with (
        patch("app.modules.lost_found.service.get_firestore_client", return_value=db),
        patch(
            "app.modules.lost_found.service.firestore.transactional",
            new=transactional_identity,
        ),
    ):
        review_claim("claim", "reviewer", "STAFF", "campus", {"decision": "APPROVED"})

    writes = db.transactions[0].writes
    rejected_ids = {
        ref.id
        for operation, ref, data in writes
        if operation == "update" and data.get("status") == "REJECTED"
    }
    assert rejected_ids == {"other-pending", "other-disputed"}
    competing_audits = [
        data
        for operation, ref, data in writes
        if operation == "set" and data.get("action") == "CLAIM_REJECTED_COMPETING"
    ]
    assert len(competing_audits) == 2
    assert {competitor.id for competitor in competitors} >= rejected_ids


def test_approval_refuses_competitor_count_over_transaction_write_limit():
    """Verify approval refuses competitor count over transaction write limit."""
    competitors = [
        (
            f"other-{index}",
            {
                "campusId": "campus",
                "claimantUid": f"user-{index}",
                "reportId": "report",
                "status": "PENDING",
            },
        )
        for index in range(250)
    ]
    db, _, _, _ = make_claim_db(
        {
            "campusId": "campus",
            "claimantUid": "claimant",
            "reportId": "report",
            "status": "PENDING",
        },
        {"campusId": "campus", "status": "CLAIM_PENDING"},
        competitors,
    )
    with (
        patch("app.modules.lost_found.service.get_firestore_client", return_value=db),
        patch(
            "app.modules.lost_found.service.firestore.transactional",
            new=transactional_identity,
        ),
        pytest.raises(ClaimStateError, match="too many competing claims"),
    ):
        review_claim("claim", "reviewer", "STAFF", "campus", {"decision": "APPROVED"})

    assert db.transactions[0].writes == []


def test_review_transaction_retry_deduplicates_notification_recipients():
    """Verify review transaction retry deduplicates notification recipients."""
    db, _, _, _ = make_claim_db(
        {
            "campusId": "campus",
            "claimantUid": "claimant",
            "reportId": "report",
            "status": "PENDING",
        },
        {"campusId": "campus", "status": "CLAIM_PENDING"},
        [
            (
                "other-1",
                {
                    "campusId": "campus",
                    "claimantUid": "same-user",
                    "reportId": "report",
                    "status": "PENDING",
                },
            ),
            (
                "other-2",
                {
                    "campusId": "campus",
                    "claimantUid": "same-user",
                    "reportId": "report",
                    "status": "DISPUTED",
                },
            ),
            (
                "other-3",
                {
                    "campusId": "campus",
                    "claimantUid": "second-user",
                    "reportId": "report",
                    "status": "PENDING",
                },
            ),
        ],
    )
    attempts = []

    def retrying_transactional(function):
        """Perform the retrying transactional operation."""

        def invoke(_transaction):
            """Perform the invoke operation."""
            function(FakeTransaction())
            final_transaction = FakeTransaction()
            attempts.append(final_transaction)
            return function(final_transaction)

        return invoke

    with (
        patch("app.modules.lost_found.service.get_firestore_client", return_value=db),
        patch(
            "app.modules.lost_found.service.firestore.transactional",
            new=retrying_transactional,
        ),
    ):
        result = review_claim(
            "claim", "reviewer", "STAFF", "campus", {"decision": "APPROVED"}
        )

    assert result["_competing_claimant_uids"] == ["same-user", "second-user"]
    assert attempts
    events = attempts[0].events
    assert events[:3] == ["read", "read", "query"]


def report_for_closing(status="CLAIM_PENDING", campus_id="campus"):
    """Perform the report for closing operation."""
    return {
        "reporterUid": "owner",
        "campusId": campus_id,
        "reportType": "LOST",
        "itemTitle": "Bag",
        "description": "Black bag",
        "category": "BAGS",
        "location": "Library",
        "lostFoundDate": "2026-11-01",
        "itemCharacteristics": {},
        "images": [],
        "status": status,
        "createdAt": NOW,
        "updatedAt": NOW,
    }


def make_report_closing_db(report_data, claim_data=()):
    """Perform the make report closing db operation."""
    report_ref = TransactionRef(None, "lost_found_reports", "report", report_data)
    claims = [
        TransactionRef(
            None,
            "lost_found_claims",
            claim_id,
            {
                "reportId": "report",
                "campusId": "campus",
                "claimantUid": f"user-{claim_id}",
                "status": claim_status,
            },
        )
        for claim_id, claim_status in claim_data
    ]
    db = FakeTransactionDatabase(
        [report_ref, *claims],
        rows={"lost_found_claims": claims},
    )
    for ref in [report_ref, *claims]:
        ref.db = db
    return db, report_ref, claims


def test_close_report_cancels_all_actionable_claims_and_audits_each():
    """Verify close report cancels all actionable claims and audits each."""
    db, _, claims = make_report_closing_db(
        report_for_closing(),
        [
            ("pending-1", "PENDING"),
            ("disputed-1", "DISPUTED"),
            ("rejected-1", "REJECTED"),
        ],
    )
    with (
        patch("app.modules.lost_found.service.get_firestore_client", return_value=db),
        patch(
            "app.modules.lost_found.service.firestore.transactional",
            new=transactional_identity,
        ),
    ):
        close_report("report", "campus", "owner", "STUDENT")

    writes = db.transactions[0].writes
    cancelled = {
        ref.id: data
        for operation, ref, data in writes
        if operation == "update" and ref.collection == "lost_found_claims"
    }
    assert set(cancelled) == {"pending-1", "disputed-1"}
    assert all(item["status"] == "CANCELLED" for item in cancelled.values())
    assert all(item["reviewerUid"] == "owner" for item in cancelled.values())
    report_audit = next(
        data
        for operation, ref, data in writes
        if operation == "set" and data.get("action") == "REPORT_CLOSED"
    )
    assert report_audit["claimId"] is None
    claim_audits = [
        data
        for operation, ref, data in writes
        if operation == "set" and data.get("action") == "CLAIM_CANCELLED_REPORT_CLOSED"
    ]
    assert {item["claimId"] for item in claim_audits} == {"pending-1", "disputed-1"}
    assert claims[2].id not in cancelled


def test_close_report_reads_report_and_claims_before_writes():
    """Verify close report reads report and claims before writes."""
    db, _, _ = make_report_closing_db(
        report_for_closing(),
        [("pending", "PENDING")],
    )
    with (
        patch("app.modules.lost_found.service.get_firestore_client", return_value=db),
        patch(
            "app.modules.lost_found.service.firestore.transactional",
            new=transactional_identity,
        ),
    ):
        close_report("report", "campus", "owner", "STUDENT")

    events = db.transactions[0].events
    first_write = events.index("write")
    assert events[:first_write] == ["read", "query"]
    assert all(event == "write" for event in events[first_write:])


def test_close_report_refuses_claim_count_that_exceeds_firestore_write_limit():
    """Verify close report refuses claim count that exceeds firestore write limit."""
    active_claims = [(f"pending-{index}", "PENDING") for index in range(250)]
    db, _, _ = make_report_closing_db(report_for_closing(), active_claims)
    with (
        patch("app.modules.lost_found.service.get_firestore_client", return_value=db),
        patch(
            "app.modules.lost_found.service.firestore.transactional",
            new=transactional_identity,
        ),
        pytest.raises(ReportStateError, match="too many active claims"),
    ):
        close_report("report", "campus", "owner", "STUDENT")

    assert db.transactions[0].writes == []


def test_close_report_rejects_missing_report():
    """Verify close report rejects missing report."""
    db, _, _ = make_report_closing_db({})
    report_ref = db.collection("lost_found_reports").document("report")
    report_ref.data = {}
    with (
        patch("app.modules.lost_found.service.get_firestore_client", return_value=db),
        patch(
            "app.modules.lost_found.service.firestore.transactional",
            new=transactional_identity,
        ),
        pytest.raises(ReportNotFoundError),
    ):
        close_report("report", "campus", "owner", "STUDENT")
    assert db.transactions[0].writes == []


def test_close_report_rejects_cross_campus_report():
    """Verify close report rejects cross campus report."""
    db, _, _ = make_report_closing_db(report_for_closing(campus_id="other"))
    with (
        patch("app.modules.lost_found.service.get_firestore_client", return_value=db),
        patch(
            "app.modules.lost_found.service.firestore.transactional",
            new=transactional_identity,
        ),
        pytest.raises(ReportCampusMismatchError),
    ):
        close_report("report", "campus", "owner", "STUDENT")
    assert db.transactions[0].writes == []


@pytest.mark.parametrize("status", ["CLOSED", "RESOLVED", "MATCHED"])
def test_close_report_rejects_already_terminal_report(status):
    """Verify close report rejects already terminal report."""
    db, _, _ = make_report_closing_db(report_for_closing(status=status))
    with (
        patch("app.modules.lost_found.service.get_firestore_client", return_value=db),
        patch(
            "app.modules.lost_found.service.firestore.transactional",
            new=transactional_identity,
        ),
        pytest.raises(ReportStateError),
    ):
        close_report("report", "campus", "owner", "STUDENT")
    assert db.transactions[0].writes == []


def test_matching_candidates_are_fetched_in_bounded_exhaustive_pages():
    """Verify matching candidates are fetched in bounded exhaustive pages."""

    def candidate_snapshot(candidate_id):
        """Perform the candidate snapshot operation."""
        data = report_for_closing(status="OPEN")
        data["reportType"] = "FOUND"
        return snapshot(data=data, report_id=candidate_id)

    pages = [
        [candidate_snapshot(f"candidate-{index}") for index in range(100)],
        [candidate_snapshot(f"candidate-{index}") for index in range(100, 200)],
        [candidate_snapshot(f"candidate-{index}") for index in range(200, 205)],
    ]
    query = MagicMock()
    query.where.return_value = query
    query.order_by.return_value = query
    query.limit.return_value = query
    query.start_after.return_value = query
    query.stream.side_effect = pages
    collection = MagicMock()
    collection.where.return_value = query
    db = MagicMock()
    db.collection.return_value = collection

    with patch("app.modules.lost_found.service.get_firestore_client", return_value=db):
        candidates = list(iter_matching_reports("campus", "FOUND"))

    assert len(candidates) == 205
    assert query.stream.call_count == 3
    assert all(call.args == (100,) for call in query.limit.call_args_list)
    assert query.start_after.call_count == 2


def report_crud_audit_db():
    """Perform the report crud audit db operation."""
    report_ref = MagicMock()
    report_ref.id = "report"
    report_ref.get.return_value = snapshot(
        data=report_for_closing(status="OPEN"),
        report_id="report",
    )
    audit_ref = MagicMock()
    report_collection = MagicMock()
    report_collection.document.return_value = report_ref
    audit_collection = MagicMock()
    audit_collection.document.return_value = audit_ref
    db = MagicMock()
    db.collection.side_effect = lambda name: (
        report_collection if name == "lost_found_reports" else audit_collection
    )
    return db, report_ref, audit_ref


def test_report_creation_and_audit_share_one_transaction():
    """Verify report creation and audit share one transaction."""
    db, report_ref, audit_ref = report_crud_audit_db()
    transaction = MagicMock()
    db.transaction.return_value = transaction

    with (
        patch("app.modules.lost_found.service.get_firestore_client", return_value=db),
        patch(
            "app.modules.lost_found.service.firestore.transactional",
            new=transactional_identity,
        ),
    ):
        create_report(
            "owner",
            "campus",
            {
                "report_type": "LOST",
                "item_title": "Bag",
                "description": "Black bag",
                "category": "BAGS",
                "location": "Library",
                "lost_found_date": date(2026, 11, 1),
            },
        )

    assert transaction.set.call_args_list[0].args[0] is report_ref
    assert transaction.set.call_args_list[1].args[0] is audit_ref
    assert transaction.set.call_args_list[1].args[1]["action"] == "REPORT_CREATED"
    assert transaction.set.call_args_list[1].args[1]["claimId"] is None
    report_ref.set.assert_not_called()
    audit_ref.set.assert_not_called()


def test_report_update_and_audit_share_one_transaction():
    """Verify report update and audit share one transaction."""
    db, report_ref, audit_ref = report_crud_audit_db()
    transaction = MagicMock()
    db.transaction.return_value = transaction

    with (
        patch("app.modules.lost_found.service.get_firestore_client", return_value=db),
        patch(
            "app.modules.lost_found.service.firestore.transactional",
            new=transactional_identity,
        ),
    ):
        update_report(
            "report",
            {"item_title": "Updated bag"},
            "campus",
            "owner",
            "STUDENT",
        )

    transaction.update.assert_called_once()
    assert transaction.update.call_args.args[0] is report_ref
    assert transaction.set.call_args.args[0] is audit_ref
    assert transaction.set.call_args.args[1]["action"] == "REPORT_UPDATED"
    report_ref.update.assert_not_called()
    audit_ref.set.assert_not_called()


def test_cancel_claim_rejects_missing_report_before_writes():
    """Verify cancel claim rejects missing report before writes."""
    db, claim, report, _ = make_claim_db(
        {
            "campusId": "campus",
            "claimantUid": "claimant",
            "reportId": "report",
            "status": "PENDING",
        },
        {},
    )
    with (
        patch("app.modules.lost_found.service.get_firestore_client", return_value=db),
        patch(
            "app.modules.lost_found.service.firestore.transactional",
            new=transactional_identity,
        ),
        pytest.raises(ReportNotFoundError),
    ):
        cancel_claim("claim", "claimant", "STUDENT", "campus")

    assert db.transactions[0].writes == []
    assert db.transactions[0].events == ["read", "read"]
    assert claim.data["status"] == "PENDING"
    assert not report.data


def test_cancel_claim_rejects_cross_campus_report_before_writes():
    """Verify cancel claim rejects cross campus report before writes."""
    db, _, _, _ = make_claim_db(
        {
            "campusId": "campus",
            "claimantUid": "claimant",
            "reportId": "report",
            "status": "PENDING",
        },
        {"campusId": "other-campus", "status": "CLAIM_PENDING"},
    )
    with (
        patch("app.modules.lost_found.service.get_firestore_client", return_value=db),
        patch(
            "app.modules.lost_found.service.firestore.transactional",
            new=transactional_identity,
        ),
        pytest.raises(ReportCampusMismatchError),
    ):
        cancel_claim("claim", "claimant", "STUDENT", "campus")

    assert db.transactions[0].writes == []
    assert db.transactions[0].events == ["read", "read"]


@pytest.mark.parametrize("terminal_status", ["CLOSED", "RESOLVED", "MATCHED"])
def test_cancel_claim_does_not_change_terminal_report(terminal_status):
    """Verify cancel claim does not change terminal report."""
    db, _, report, _ = make_claim_db(
        {
            "campusId": "campus",
            "claimantUid": "claimant",
            "reportId": "report",
            "status": "PENDING",
        },
        {"campusId": "campus", "status": terminal_status},
    )
    with (
        patch("app.modules.lost_found.service.get_firestore_client", return_value=db),
        patch(
            "app.modules.lost_found.service.firestore.transactional",
            new=transactional_identity,
        ),
        pytest.raises(ReportStateError),
    ):
        cancel_claim("claim", "claimant", "STUDENT", "campus")

    assert db.transactions[0].writes == []
    assert report.data["status"] == terminal_status
    assert db.transactions[0].events == ["read", "read"]


def test_cancel_claim_reopens_report_only_without_other_actionable_claims():
    """Verify cancel claim reopens report only without other actionable claims."""
    db, _, report, _ = make_claim_db(
        {
            "campusId": "campus",
            "claimantUid": "claimant",
            "reportId": "report",
            "status": "PENDING",
        },
        {"campusId": "campus", "status": "CLAIM_PENDING"},
    )
    with (
        patch("app.modules.lost_found.service.get_firestore_client", return_value=db),
        patch(
            "app.modules.lost_found.service.firestore.transactional",
            new=transactional_identity,
        ),
    ):
        cancel_claim("claim", "claimant", "STUDENT", "campus")

    writes = db.transactions[0].writes
    report_updates = [
        data
        for operation, ref, data in writes
        if operation == "update" and ref.id == "report"
    ]
    assert len(report_updates) == 1
    assert report_updates[0]["status"] == "OPEN"
    assert db.transactions[0].events[:3] == ["read", "read", "query"]


def test_cancel_claim_keeps_report_pending_when_other_claim_is_actionable():
    """Verify cancel claim keeps report pending when other claim is actionable."""
    db, _, report, _ = make_claim_db(
        {
            "campusId": "campus",
            "claimantUid": "claimant",
            "reportId": "report",
            "status": "PENDING",
        },
        {"campusId": "campus", "status": "CLAIM_PENDING"},
        [
            (
                "other",
                {
                    "campusId": "campus",
                    "claimantUid": "other-user",
                    "reportId": "report",
                    "status": "DISPUTED",
                },
            )
        ],
    )
    with (
        patch("app.modules.lost_found.service.get_firestore_client", return_value=db),
        patch(
            "app.modules.lost_found.service.firestore.transactional",
            new=transactional_identity,
        ),
    ):
        cancel_claim("claim", "claimant", "STUDENT", "campus")

    report_updates = [
        data
        for operation, ref, data in db.transactions[0].writes
        if operation == "update" and ref.id == "report"
    ]
    assert report_updates == []
    assert report.data["status"] == "CLAIM_PENDING"
