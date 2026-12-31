"""Synthetic, explicitly opted-in model evaluation of title matching."""

import hashlib
import json
import time
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from pydantic import BaseModel

from careersignal.ai_observability import synthetic_evaluation_trace
from careersignal.assistant_search import AssistantTitleSelection
from careersignal.llm_gateway import (
    CloudflareSettings,
    OllamaSettings,
    OpenRouterSettings,
    plan_job_search,
)

CASES_PATH = (
    Path(__file__).parent.parent
    / "scripts/evaluation/assistant_title_cases.json"
)
DATASET = CASES_PATH.read_bytes()
DATASET_SHA256 = hashlib.sha256(DATASET).hexdigest()


class TitleCase(BaseModel):
    id: str
    questions: list[str]
    titles: list[str]
    expected: list[int]


CASES = [TitleCase.model_validate(case) for case in json.loads(DATASET)]


def selection_metrics(
    selected: list[int], expected: list[int], title_count: int
) -> tuple[float, float]:
    """Reject invalid IDs before calculating per-case precision and recall."""
    if len(set(selected)) != len(selected) or any(
        index < 0 or index >= title_count for index in selected
    ):
        raise ValueError("Invalid selected title indices")
    actual_set, expected_set = set(selected), set(expected)
    matches = len(actual_set & expected_set)
    precision = matches / len(actual_set) if actual_set else 1.0
    recall = matches / len(expected_set) if expected_set else 1.0
    return precision, recall


@pytest.mark.live_model_evaluation
@pytest.mark.parametrize("case", CASES, ids=lambda case: case.id)
def test_model_selects_relevant_titles(
    case: TitleCase,
    model_settings: tuple[
        OpenRouterSettings, CloudflareSettings, OllamaSettings | None
    ],
    model_client: httpx.Client,
    record_property: Callable[[str, object], None],
) -> None:
    settings, cloudflare, ollama = model_settings
    record_property("dataset_sha256", DATASET_SHA256)
    started = time.monotonic()
    try:
        with synthetic_evaluation_trace():
            result = plan_job_search(
                settings,
                case.questions,
                client=model_client,
                cloudflare_settings=cloudflare,
                cloud_approved=True,
                ollama_settings=ollama,
                titles=case.titles,
            )
    finally:
        record_property(
            "latency_seconds", round(time.monotonic() - started, 3)
        )
    record_property("provider", result.provider)
    record_property("model", result.model)
    record_property("fallback_reason", result.fallback_reason or "")
    selected = AssistantTitleSelection.model_validate_json(
        result.arguments
    ).selected
    precision, recall = selection_metrics(
        selected, case.expected, len(case.titles)
    )
    record_property("precision", precision)
    record_property("recall", recall)
    assert set(selected) == set(case.expected)


@pytest.mark.parametrize(
    ("selected", "expected", "precision", "recall"),
    [
        ([0, 2], [0, 1], 0.5, 0.5),
        ([], [0], 1.0, 0.0),
        ([0], [], 0.0, 1.0),
        ([], [], 1.0, 1.0),
    ],
)
def test_selection_metrics(
    selected: list[int], expected: list[int], precision: float, recall: float
) -> None:
    assert selection_metrics(selected, expected, 3) == (precision, recall)


@pytest.mark.parametrize("selected", [[-1], [3], [0, 0]])
def test_selection_metrics_reject_invalid_ids(selected: list[int]) -> None:
    with pytest.raises(ValueError, match="Invalid selected title indices"):
        selection_metrics(selected, [0], 3)


def test_title_fixture_labels_are_valid() -> None:
    assert len({case.id for case in CASES}) == len(CASES)
    for case in CASES:
        assert case.questions and case.titles
        assert selection_metrics(
            case.expected, case.expected, len(case.titles)
        ) == (1.0, 1.0)
