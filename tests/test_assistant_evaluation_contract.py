"""Offline checks for the live evaluation's consent and reporting."""

from collections.abc import Iterator
from unittest.mock import MagicMock

import conftest
import httpx
import pytest
import test_assistant_interpretation_evaluation as evaluation

from careersignal.llm_gateway import (
    CloudflareSettings,
    GenerationUnavailable,
    OpenRouterSettings,
    ToolResult,
)


def test_live_cases_are_skipped_without_opt_in() -> None:
    config = MagicMock(spec=pytest.Config)
    config.getoption.return_value = False
    live_item = MagicMock(spec=pytest.Item)
    live_item.keywords = {"live_model_evaluation": True}
    ordinary_item = MagicMock(spec=pytest.Item)
    ordinary_item.keywords = {}
    conftest.pytest_collection_modifyitems(config, [live_item, ordinary_item])
    live_item.add_marker.assert_called_once()
    ordinary_item.add_marker.assert_not_called()


def test_live_cases_run_only_when_opted_in() -> None:
    config = MagicMock(spec=pytest.Config)
    config.getoption.return_value = True
    item = MagicMock(spec=pytest.Item)
    conftest.pytest_collection_modifyitems(config, [item])
    item.add_marker.assert_not_called()


def test_model_results_are_compared_and_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case = evaluation.CASES[0]
    result = ToolResult(
        case.expected.model_dump_json(), "test-model", provider="fake"
    )
    monkeypatch.setattr(evaluation, "plan_job_search", lambda *a, **k: result)
    clock: Iterator[float] = iter([1.0, 1.25])
    monkeypatch.setattr("time.monotonic", lambda: next(clock))
    properties: dict[str, object] = {}
    settings = (OpenRouterSettings("", ""), CloudflareSettings("", ""), None)
    with httpx.Client() as client:
        evaluation.test_model_interprets_search_filters(
            case, settings, client, properties.__setitem__
        )
    assert properties == {
        "dataset_sha256": evaluation.DATASET_SHA256,
        "latency_seconds": 0.25,
        "provider": "fake",
        "model": "test-model",
        "fallback_reason": "",
    }


def test_failure_still_records_latency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*args: object, **kwargs: object) -> ToolResult:
        raise GenerationUnavailable("unavailable")

    monkeypatch.setattr(evaluation, "plan_job_search", fail)
    clock: Iterator[float] = iter([1.0, 1.5])
    monkeypatch.setattr("time.monotonic", lambda: next(clock))
    properties: dict[str, object] = {}
    settings = (OpenRouterSettings("", ""), CloudflareSettings("", ""), None)
    with httpx.Client() as client, pytest.raises(GenerationUnavailable):
        evaluation.test_model_interprets_search_filters(
            evaluation.CASES[0], settings, client, properties.__setitem__
        )
    assert properties["latency_seconds"] == 0.5


def test_live_opt_ins_are_independent() -> None:
    config = MagicMock(spec=pytest.Config)
    config.getoption.side_effect = lambda option: (
        option == "--live-model-evaluation"
    )
    model = MagicMock(spec=pytest.Item)
    model.keywords = {"live_model_evaluation": True}
    provider = MagicMock(spec=pytest.Item)
    provider.keywords = {"live_provider_benchmark": True}
    dataset = MagicMock(spec=pytest.Item)
    dataset.keywords = {"skill_dataset_evaluation": True}
    conftest.pytest_collection_modifyitems(config, [model, provider, dataset])
    model.add_marker.assert_not_called()
    provider.add_marker.assert_called_once()
    dataset.add_marker.assert_called_once()


def test_title_evaluation_records_quality_and_rejects_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import test_assistant_title_evaluation as titles

    case = titles.CASES[0]
    result = ToolResult('{"selected":[0]}', "test-model", provider="fake")
    monkeypatch.setattr(titles, "plan_job_search", lambda *a, **k: result)
    properties: dict[str, object] = {}
    settings = (OpenRouterSettings("", ""), CloudflareSettings("", ""), None)
    with httpx.Client() as client, pytest.raises(AssertionError):
        titles.test_model_selects_relevant_titles(
            case, settings, client, properties.__setitem__
        )
    assert properties["dataset_sha256"] == titles.DATASET_SHA256
    assert properties["provider"] == "fake"
    assert properties["model"] == "test-model"
    assert properties["precision"] == 1.0
    assert properties["recall"] == 0.5
    assert "latency_seconds" in properties


def test_should_select_ollama_without_cloud_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "CAREERSIGNAL_OLLAMA_BASE_URL", "http://127.0.0.1:11434"
    )
    monkeypatch.setenv("CAREERSIGNAL_EVALUATION_OLLAMA_MODEL", "fake-model")
    monkeypatch.setenv("OPENROUTER_API_KEY", "configured-but-unused")
    settings, cloudflare, ollama = conftest.evaluation_model_settings("ollama")
    assert not settings.cloud_enabled
    assert not cloudflare.enabled
    assert ollama is not None and ollama.model == "fake-model"


def test_should_select_openrouter_without_cloudflare(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "synthetic-key")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "account")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "token")
    monkeypatch.setenv("CAREERSIGNAL_CLOUDFLARE_FREE_PLAN_CONFIRMED", "true")
    settings, cloudflare, ollama = conftest.evaluation_model_settings(
        "openrouter"
    )
    assert settings.cloud_enabled
    assert not cloudflare.enabled
    assert ollama is None
