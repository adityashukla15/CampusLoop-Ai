"""Provide matching service application functionality."""

from datetime import date
import heapq
from collections.abc import Callable, Iterable
from typing import Any
import math

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from app.modules.lost_found.enums import ReportStatus


DEFAULT_WEIGHTS = {
    "title": 0.30,
    "description": 0.25,
    "category": 0.20,
    "location": 0.15,
    "date": 0.10,
}


def _text_similarity(left: str, right: str) -> float:
    """Perform the text similarity operation."""
    if not isinstance(left, str) or not isinstance(right, str):
        return 0.0
    if not left.strip() or not right.strip():
        return 0.0
    try:
        vectorizer = TfidfVectorizer(stop_words="english")
        matrix = vectorizer.fit_transform([left.lower(), right.lower()])
    except ValueError:
        return 0.0
    return float(cosine_similarity(matrix[0], matrix[1])[0][0])


def _location_similarity(left: str, right: str) -> float:
    """Perform the location similarity operation."""
    left_normalized = left.lower().strip()
    right_normalized = right.lower().strip()
    if left_normalized == right_normalized:
        return 1.0
    return _text_similarity(left_normalized, right_normalized)


def _date_similarity(left: date | str, right: date | str) -> float:
    """Perform the date similarity operation."""
    if left is None or right is None:
        return 0.0
    try:
        if isinstance(left, str):
            left = date.fromisoformat(left)
        if isinstance(right, str):
            right = date.fromisoformat(right)
    except (TypeError, ValueError):
        return 0.0
    difference = abs((left - right).days)
    if difference == 0:
        return 1.0
    if difference >= 30:
        return 0.0
    return max(0.0, 1.0 - (difference / 30.0))


def calculate_match(
    source: dict[str, Any],
    candidate: dict[str, Any],
    weights: dict[str, float] | None = None,
) -> dict[str, Any] | None:
    """Calculate match."""
    weights = weights or DEFAULT_WEIGHTS
    if set(weights) != set(DEFAULT_WEIGHTS):
        return None
    numeric_weights = {}
    for key, weight in weights.items():
        if not isinstance(weight, (int, float)) or isinstance(weight, bool):
            return None
        if not math.isfinite(float(weight)) or float(weight) < 0:
            return None
        numeric_weights[key] = float(weight)
    weight_total = sum(numeric_weights.values())
    if weight_total <= 0:
        return None
    weights = {key: weight / weight_total for key, weight in numeric_weights.items()}

    def value(
        report: dict[str, Any], snake: str, camel: str, default: Any = None
    ) -> Any:
        """Perform the value operation."""
        return report.get(snake, report.get(camel, default))

    source_id = value(source, "id", "id")
    candidate_id = value(candidate, "id", "id")
    if source_id == candidate_id:
        return None
    source_campus = value(source, "campus_id", "campusId")
    candidate_campus = value(candidate, "campus_id", "campusId")
    if source_campus != candidate_campus:
        return None
    source_type = value(source, "report_type", "reportType")
    candidate_type = value(candidate, "report_type", "reportType")
    if hasattr(source_type, "value"):
        source_type = source_type.value
    if hasattr(candidate_type, "value"):
        candidate_type = candidate_type.value
    if source_type == candidate_type:
        return None
    source_status = value(source, "status", "status")
    candidate_status = value(candidate, "status", "status")
    if hasattr(source_status, "value"):
        source_status = source_status.value
    if hasattr(candidate_status, "value"):
        candidate_status = candidate_status.value
    incompatible_statuses = (
        ReportStatus.CLOSED.value,
        ReportStatus.RESOLVED.value,
        ReportStatus.MATCHED.value,
        ReportStatus.CLAIM_PENDING.value,
    )
    if source_status in incompatible_statuses:
        return None
    if candidate_status in incompatible_statuses:
        return None

    title_score = _text_similarity(
        value(source, "item_title", "itemTitle", ""),
        value(candidate, "item_title", "itemTitle", ""),
    )
    description_score = _text_similarity(
        value(source, "description", "description", ""),
        value(candidate, "description", "description", ""),
    )
    source_category = value(source, "category", "category")
    candidate_category = value(candidate, "category", "category")
    category_score = 1.0 if source_category == candidate_category else 0.0
    location_score = _location_similarity(
        value(source, "location", "location", ""),
        value(candidate, "location", "location", ""),
    )
    date_score = _date_similarity(
        value(source, "lost_found_date", "lostFoundDate"),
        value(candidate, "lost_found_date", "lostFoundDate"),
    )

    factors = {
        "title": round(title_score, 4),
        "description": round(description_score, 4),
        "category": round(category_score, 4),
        "location": round(location_score, 4),
        "date": round(date_score, 4),
    }
    similarity_score = (
        weights["title"] * title_score
        + weights["description"] * description_score
        + weights["category"] * category_score
        + weights["location"] * location_score
        + weights["date"] * date_score
    )
    similarity_score = round(min(1.0, max(0.0, similarity_score)), 4)
    confidence_score = round(
        min(1.0, similarity_score * (0.75 + 0.25 * category_score)), 4
    )

    factors_text = []
    if category_score == 1.0:
        factors_text.append("same category")
    if location_score >= 0.8:
        factors_text.append("similar location")
    if date_score >= 0.8:
        factors_text.append("close date")
    if title_score >= 0.5:
        factors_text.append("similar title")
    if not factors_text:
        factors_text.append("limited textual or date similarity")

    return {
        "candidate_report_id": candidate_id,
        "similarity_score": similarity_score,
        "confidence_score": confidence_score,
        "matching_factors": factors,
        "explanation": "Potential opposite-type match with "
        + ", ".join(factors_text)
        + ".",
    }


def find_matches(
    source: dict[str, Any],
    candidates: Iterable[dict[str, Any]],
    weights: dict[str, float] | None = None,
    max_results: int | None = None,
    on_match: Callable[[dict[str, Any], dict[str, Any]], None] | None = None,
) -> list[dict[str, Any]]:
    """Perform the find matches operation."""
    if max_results is not None and max_results < 1:
        raise ValueError("max_results must be positive.")

    def matching_results():
        """Perform the matching results operation."""
        for candidate in candidates:
            match = calculate_match(source, candidate, weights)
            if match:
                if on_match is not None:
                    on_match(match, candidate)
                yield match

    def sort_key(item):
        return (
            -item["confidence_score"],
            -item["similarity_score"],
            item["candidate_report_id"],
        )

    if max_results is not None:
        return heapq.nsmallest(max_results, matching_results(), key=sort_key)

    matches = list(matching_results())
    return sorted(matches, key=sort_key)
