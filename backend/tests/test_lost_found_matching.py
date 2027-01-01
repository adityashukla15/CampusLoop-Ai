"""Provide test lost found matching functionality and tests."""

from datetime import date, timedelta

import pytest

from app.modules.lost_found.matching_service import calculate_match, find_matches


def report(
    report_id,
    report_type,
    title="Black backpack",
    campus="campus-1",
    category="BAGS",
    location="Library",
    days=0,
):
    """Perform the report operation."""
    return {
        "id": report_id,
        "campus_id": campus,
        "report_type": report_type,
        "item_title": title,
        "description": "Black backpack with a laptop compartment",
        "category": category,
        "location": location,
        "lost_found_date": date.today() - timedelta(days=days),
        "status": "OPEN",
    }


def test_relevant_lost_found_pair_matches():
    """Verify relevant lost found pair matches."""
    lost = report("lost", "LOST")
    found = report("found", "FOUND")
    match = calculate_match(lost, found)
    assert match is not None
    assert match["candidate_report_id"] == "found"


def test_category_mismatch_reduces_score():
    """Verify category mismatch reduces score."""
    lost = report("lost", "LOST")
    found = report("found", "FOUND", category="OTHER")
    match = calculate_match(lost, found)
    assert match["matching_factors"]["category"] == 0.0


def test_different_campus_excluded():
    """Verify different campus excluded."""
    lost = report("lost", "LOST")
    found = report("found", "FOUND", campus="campus-2")
    assert calculate_match(lost, found) is None


def test_same_report_excluded():
    """Verify same report excluded."""
    lost = report("lost", "LOST")
    assert calculate_match(lost, lost) is None


def test_matches_are_ranked_by_confidence():
    """Verify matches are ranked by confidence."""
    source = report("lost", "LOST")
    exact = report("exact", "FOUND")
    weak = report(
        "weak",
        "FOUND",
        title="Blue umbrella",
        category="ACCESSORIES",
        location="Canteen",
    )
    matches = find_matches(source, [weak, exact])
    assert matches[0]["candidate_report_id"] == "exact"


def test_terminal_statuses_are_excluded():
    """Verify terminal statuses are excluded."""
    source = report("lost", "LOST")
    resolved = report("resolved", "FOUND")
    resolved["status"] = "RESOLVED"
    claim_pending = report("pending", "FOUND")
    claim_pending["status"] = "CLAIM_PENDING"
    assert calculate_match(source, resolved) is None
    assert calculate_match(source, claim_pending) is None


def test_invalid_weights_are_rejected():
    """Verify invalid weights are rejected."""
    source = report("lost", "LOST")
    candidate = report("found", "FOUND")
    assert calculate_match(source, candidate, {"title": -1.0}) is None


def test_malformed_date_and_missing_description_are_safe():
    """Verify malformed date and missing description are safe."""
    source = report("lost", "LOST")
    source["lost_found_date"] = "not-a-date"
    source["description"] = None
    candidate = report("found", "FOUND")
    match = calculate_match(source, candidate)
    assert match is not None
    assert 0 <= match["similarity_score"] <= 1
    assert 0 <= match["confidence_score"] <= 1


@pytest.mark.parametrize("text", ["!!! ???", "the and is"])
def test_punctuation_and_stopword_only_text_are_safe(text):
    """Verify punctuation and stopword only text are safe."""
    source = report("lost", "LOST", title=text, location=text)
    candidate = report("found", "FOUND", title=text, location=text)

    match = calculate_match(source, candidate)

    assert match is not None
    assert 0 <= match["similarity_score"] <= 1


def test_large_candidate_set_is_processed_without_dropping_matches():
    """Verify large candidate set is processed without dropping matches."""
    source = report("lost", "LOST", title="!!!", location="???")
    candidates = [
        report(f"found-{index:04}", "FOUND", title="!!!", location="???")
        for index in range(250)
    ]

    matches = find_matches(source, candidates)

    assert len(matches) == len(candidates)
    assert {match["candidate_report_id"] for match in matches} == {
        candidate["id"] for candidate in candidates
    }


def test_equal_ranked_matches_have_deterministic_identifier_order():
    """Verify equal ranked matches have deterministic identifier order."""
    source = report("lost", "LOST")
    candidates = [
        report("found-z", "FOUND"),
        report("found-a", "FOUND"),
        report("found-m", "FOUND"),
    ]

    matches = find_matches(source, candidates)

    assert [match["candidate_report_id"] for match in matches] == [
        "found-a",
        "found-m",
        "found-z",
    ]


def test_bounded_ranking_exhausts_candidates_but_retains_only_top_results():
    """Verify bounded ranking exhausts candidates but retains only top results."""
    source = report("lost", "LOST", title="!!!", location="???")
    candidates = [
        report(f"found-{index:04}", "FOUND", title="!!!", location="???")
        for index in range(250)
    ]
    processed = []

    matches = find_matches(
        source,
        iter(candidates),
        max_results=11,
        on_match=lambda match, candidate: processed.append(candidate["id"]),
    )

    assert len(processed) == 250
    assert len(matches) == 11
    assert [match["candidate_report_id"] for match in matches] == [
        f"found-{index:04}" for index in range(11)
    ]
