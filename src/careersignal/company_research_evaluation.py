"""Deterministic offline evaluation for company-research grounding."""

from dataclasses import dataclass


@dataclass(frozen=True)
class GroundingCase:
    """A fictional answer and its approved source/evidence identifiers."""

    case_id: str
    answer: str
    citation_ids: tuple[str, ...]
    supported_citation_ids: tuple[str, ...]
    expected_unsupported_claim_count: int = 0


@dataclass(frozen=True)
class GroundingResult:
    """Claim/citation metrics without storing source or candidate text."""

    case_id: str
    citation_precision: float
    citation_recall: float
    unsupported_claim_count: int
    passed: bool


def evaluate_grounding(case: GroundingCase) -> GroundingResult:
    """Compare cited evidence identifiers against approved support."""
    approved = set(case.supported_citation_ids)
    cited = set(case.citation_ids)
    true_positives = len(cited & approved)
    precision = true_positives / len(cited) if cited else 1.0
    recall = true_positives / len(approved) if approved else 1.0
    unsupported = len(cited - approved)
    passed = (
        unsupported == case.expected_unsupported_claim_count
        and unsupported == 0
        and bool(case.answer)
    )
    return GroundingResult(
        case_id=case.case_id,
        citation_precision=precision,
        citation_recall=recall,
        unsupported_claim_count=unsupported,
        passed=passed,
    )


def evaluate_grounding_cases(
    cases: tuple[GroundingCase, ...],
) -> dict[str, object]:
    """Return aggregate reproducible metrics for synthetic fixtures."""
    results = tuple(evaluate_grounding(case) for case in cases)
    passed = sum(1 for result in results if result.passed)
    unsupported = sum(result.unsupported_claim_count for result in results)
    average_precision = (
        sum(result.citation_precision for result in results) / len(results)
        if results
        else 0.0
    )
    average_recall = (
        sum(result.citation_recall for result in results) / len(results)
        if results
        else 0.0
    )
    return {
        "case_count": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "unsupported_claim_count": unsupported,
        "average_citation_precision": average_precision,
        "average_citation_recall": average_recall,
    }
