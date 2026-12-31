"""Opt-in live model evaluation against synthetic filter expectations."""

import hashlib
import json
import time
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from pydantic import BaseModel

from careersignal.ai_observability import synthetic_evaluation_trace
from careersignal.assistant_search import AssistantSearchFilters
from careersignal.llm_gateway import (
    CloudflareSettings,
    OllamaSettings,
    OpenRouterSettings,
    plan_job_search,
)

CASES_PATH = (
    Path(__file__).parent.parent
    / "scripts/evaluation/assistant_interpretation_cases.json"
)
DATASET = CASES_PATH.read_bytes()
DATASET_SHA256 = hashlib.sha256(DATASET).hexdigest()


class EvaluationCase(BaseModel):
    id: str
    questions: list[str]
    expected: AssistantSearchFilters


CASES = [EvaluationCase.model_validate(case) for case in json.loads(DATASET)]


@pytest.mark.live_model_evaluation
@pytest.mark.parametrize("case", CASES, ids=lambda case: case.id)
def test_model_interprets_search_filters(
    case: EvaluationCase,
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
            )
    finally:
        record_property(
            "latency_seconds", round(time.monotonic() - started, 3)
        )
    record_property("provider", result.provider)
    record_property("model", result.model)
    record_property("fallback_reason", result.fallback_reason or "")
    actual = AssistantSearchFilters.model_validate_json(result.arguments)
    assert comparable(actual) == comparable(case.expected)


def comparable(filters: AssistantSearchFilters) -> dict[str, object]:
    """Free text varies by model, so only its presence is compared."""
    return {
        **filters.model_dump(),
        "role": bool(filters.role),
        "semantic_intent": bool(filters.semantic_intent),
    }
