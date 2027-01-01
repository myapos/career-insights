"""Assistant contracts use synthetic data and fake model calls."""

import json
import os
from collections.abc import Iterator
from dataclasses import asdict, replace
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock
from uuid import uuid4

import httpx
import psycopg
import pytest
from fastapi import HTTPException, Request
from psycopg import sql
from pydantic import ValidationError

from careersignal import api, assistant_cache, assistant_search, read_models
from careersignal.llm_gateway import (
    CloudflareSettings,
    GenerationUnavailable,
    ListingEvaluation,
    OllamaSettings,
    OpenRouterSettings,
    ToolResult,
    plan_job_search,
)
from careersignal.read_models import JobFilters

ORIGIN = "http://127.0.0.1:5173"


@pytest.fixture(autouse=True)
def isolate_assistant_caches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(assistant_cache, "title_cache", {})
    monkeypatch.setattr(assistant_cache, "plan_cache", {})


def request(origin: str = ORIGIN) -> Request:
    return Request({"type": "http", "headers": [(b"origin", origin.encode())]})


@pytest.mark.parametrize("tracing_enabled", [False, True])
def test_should_search_when_tracing_cannot_load_auth_configuration(
    monkeypatch: pytest.MonkeyPatch,
    tracing_enabled: bool,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    monkeypatch.setenv(
        "CAREERSIGNAL_LANGFUSE_ENABLED", str(tracing_enabled).lower()
    )
    monkeypatch.setenv(
        "CAREERSIGNAL_LANGFUSE_BASE_URL", "http://127.0.0.1:3000"
    )
    monkeypatch.setenv("CAREERSIGNAL_LANGFUSE_PUBLIC_KEY", "public")
    monkeypatch.setenv("CAREERSIGNAL_LANGFUSE_SECRET_KEY", "secret")

    def unavailable_auth() -> None:
        raise HTTPException(503, "Google sign-in configuration is incomplete.")

    auth = Mock(side_effect=unavailable_auth)
    monkeypatch.setattr(api, "configured_google_auth", auth)
    monkeypatch.setattr(api, "read_database", lambda: iter([object()]))
    monkeypatch.setattr(api, "count_current_jobs", lambda *_args: 0)
    monkeypatch.setattr(api, "current_jobs", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(
        api,
        "plan_job_search",
        lambda *_args, **_kwargs: ToolResult("{}", "fixture"),
    )
    result = api.assistant_search(
        api.AssistantSearchRequest(questions=["jobs"], cloud_approved=True),
        request(),
        uuid4(),
    )
    assert result["total"] == 0
    assert auth.call_count == int(tracing_enabled)
    assert (
        "langfuse_trace_eligibility_failed" in caplog.text
    ) is tracing_enabled
    assert "Google sign-in configuration is incomplete" not in caplog.text


def test_search_uses_validated_filters_and_prevents_replay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    monkeypatch.setenv("CAREERSIGNAL_WEB_ORIGIN", ORIGIN)
    monkeypatch.setattr(
        api,
        "plan_job_search",
        lambda *_args, **_kwargs: ToolResult(
            '{"skill":"Python","work_policy":"remote"}',
            "example:free",
        ),
    )
    captured: list[JobFilters] = []

    def database() -> Iterator[Any]:
        yield object()

    def count(_database: object, filters: JobFilters) -> int:
        captured.append(filters)
        return 12

    monkeypatch.setattr(api, "read_database", database)
    monkeypatch.setattr(api, "count_current_jobs", count)
    monkeypatch.setattr(
        api,
        "current_jobs",
        lambda *_a, **_kw: [
            {
                "title": "Engineer",
                "display_source_url": "https://example.test/job",
            }
        ],
    )
    key = uuid4()
    payload = api.AssistantSearchRequest(
        questions=["remote Python jobs"], cloud_approved=True
    )
    result = api.assistant_search(payload, request(), key)
    with pytest.raises(HTTPException) as repeated:
        api.assistant_search(payload, request(), key)
    assert result["total"] == 12
    assert captured[0].skill == "Python"
    assert captured[0].work_policy == "remote"
    assert repeated.value.status_code == 409


def test_ollama_search_requires_local_approval_and_never_requires_cloud(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "CAREERSIGNAL_OLLAMA_BASE_URL", "http://ollama.test:11434"
    )
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("CLOUDFLARE_ACCOUNT_ID", raising=False)
    monkeypatch.setattr(api, "read_database", lambda: iter([object()]))
    monkeypatch.setattr(api, "count_current_jobs", lambda *_args: 0)
    monkeypatch.setattr(api, "current_jobs", lambda *_args, **_kw: [])
    captured: list[object] = []

    def planner(*_args: object, **kwargs: object) -> ToolResult:
        captured.append(kwargs["ollama_settings"])
        assert kwargs["cloud_approved"] is False
        return ToolResult("{}", "fixture", provider="ollama")

    monkeypatch.setattr(api, "plan_job_search", planner)
    with pytest.raises(ValidationError):
        api.AssistantSearchRequest(
            questions=["jobs"],
            cloud_approved=False,
            provider="ollama",
            model="fixture",
        )
    payload = api.AssistantSearchRequest(
        questions=["jobs"],
        cloud_approved=False,
        provider="ollama",
        model="fixture",
        local_approved=True,
    )
    result = api.assistant_search(payload, request(), uuid4())
    assert result["provider"] == "ollama"
    assert isinstance(captured[0], OllamaSettings)
    assert captured[0].model == "fixture"


def test_ollama_search_validates_tool_results_and_matches_titles() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "ollama.test"
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "fixture"}]})
        body = json.loads(request.content)
        tool = body["tools"][0]["function"]["name"]
        arguments: dict[str, object] = (
            {"role": "engineering"}
            if tool == "search_jobs"
            else {"selected": [0]}
        )
        return httpx.Response(
            200,
            json={
                "model": "fixture",
                "message": {
                    "tool_calls": [
                        {"function": {"name": tool, "arguments": arguments}}
                    ]
                },
            },
        )

    def database() -> Iterator[Any]:
        yield object()

    def count(_database: Any, filters: JobFilters) -> int:
        assert filters.selected_titles == ["engineer"]
        return 1

    dependencies = assistant_search.SearchDependencies(
        read_database=database,
        candidate_titles=lambda *_args, **_kwargs: ["engineer", "designer"],
        count_jobs=count,
        current_jobs=lambda *_args, **_kwargs: [],
        job_evidence=lambda *_args, **_kwargs: [],
        plan=plan_job_search,
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = assistant_search.search_jobs(
            assistant_search.SearchContext(
                questions=["engineering jobs"],
                cloud_approved=False,
                title_cloud_approved=False,
                settings=OpenRouterSettings("cloud-key", "", True),
                cloudflare=CloudflareSettings("", ""),
                client=client,
                ollama=OllamaSettings("http://ollama.test", "fixture"),
            ),
            dependencies,
        )
    assert result["total"] == 1
    assert result["provider"] == "ollama"
    assert result["role_matching"] == {
        "candidate_count": 2,
        "selected_titles": ["engineer"],
        "models": [
            {
                "provider": "ollama",
                "model": "fixture",
                "fallback_reason": None,
                "cached": False,
            }
        ],
    }


@pytest.mark.parametrize("role", ["", "engineer"])
def test_search_stages_run_in_order_without_fastapi(role: str) -> None:
    events: list[str] = []

    def database() -> Iterator[Any]:
        yield object()

    def planner(
        _settings: OpenRouterSettings,
        _questions: list[str],
        *,
        client: httpx.Client,
        cloudflare_settings: CloudflareSettings | None = None,
        cloud_approved: bool = False,
        titles: list[str] | None = None,
        ollama_settings: OllamaSettings | None = None,
        evaluation: ListingEvaluation | None = None,
    ) -> ToolResult:
        if titles is None:
            events.append("interpret")
            return ToolResult(json.dumps({"role": role}), "example:free")
        events.append("select titles")
        return ToolResult('{"selected":[0]}', "example:free")

    def candidates(
        _database: Any, _filters: JobFilters, *, limit: int
    ) -> list[str]:
        events.append("read titles")
        return ["engineer"]

    def count(_database: Any, filters: JobFilters) -> int:
        events.append("count")
        assert filters.selected_titles == (["engineer"] if role else None)
        return 1

    def jobs(
        _database: Any,
        *,
        limit: int = 100,
        offset: int = 0,
        search: str = "",
        filters: JobFilters | None = None,
    ) -> list[dict[str, object]]:
        events.append("fetch")
        return [{"title": "engineer"}]

    dependencies = assistant_search.SearchDependencies(
        read_database=database,
        candidate_titles=candidates,
        count_jobs=count,
        current_jobs=jobs,
        job_evidence=lambda *_args, **_kwargs: [],
        plan=planner,
    )
    with httpx.Client() as client:
        context = assistant_search.SearchContext(
            questions=["Find jobs"],
            cloud_approved=True,
            title_cloud_approved=True,
            settings=OpenRouterSettings("fake", ""),
            cloudflare=CloudflareSettings("", ""),
            client=client,
        )
        result = assistant_search.search_jobs(context, dependencies)

    assert events == (
        ["interpret", "read titles", "select titles", "read titles"]
        if role
        else ["interpret"]
    ) + ["count", "fetch"]
    assert result["total"] == 1
    assert result["jobs"] == [{"title": "engineer"}]


def test_extracted_title_selection_requires_consent() -> None:
    def database() -> Iterator[Any]:
        yield object()

    def planner(
        _settings: OpenRouterSettings,
        _questions: list[str],
        *,
        client: httpx.Client,
        cloudflare_settings: CloudflareSettings | None = None,
        cloud_approved: bool = False,
        titles: list[str] | None = None,
        ollama_settings: OllamaSettings | None = None,
        evaluation: ListingEvaluation | None = None,
    ) -> ToolResult:
        raise AssertionError("Model must not be called without consent")

    dependencies = assistant_search.SearchDependencies(
        read_database=database,
        candidate_titles=read_models.candidate_job_titles,
        count_jobs=read_models.count_current_jobs,
        current_jobs=read_models.current_jobs,
        job_evidence=read_models.current_job_evidence,
        plan=planner,
    )
    with httpx.Client() as client:
        context = assistant_search.SearchContext(
            questions=["Find engineers"],
            cloud_approved=True,
            title_cloud_approved=False,
            settings=OpenRouterSettings("fake", ""),
            cloudflare=CloudflareSettings("", ""),
            client=client,
        )
        with pytest.raises(assistant_search.TitleConsentRequired):
            assistant_search.select_titles(
                ["engineer"], "engineer", context, dependencies
            )
        without_cloud = replace(context, cloud_approved=False)
        with pytest.raises(assistant_search.CloudConsentRequired):
            assistant_search.interpret_filters(without_cloud, dependencies)
        with pytest.raises(assistant_search.CloudConsentRequired):
            assistant_search.select_titles(
                ["engineer"], "engineer", without_cloud, dependencies
            )


def test_plan_cache_reuses_validated_plan_but_reads_current_results(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    clock = SimpleNamespace(monotonic=lambda: 100.0)
    monkeypatch.setattr(api, "time", clock)
    monkeypatch.setattr(assistant_cache, "time", clock)
    calls: list[list[str]] = []
    counts = iter([1, 2, 3, 4, 5, 6])
    jobs = iter(["first job", "updated job"])

    def planner(
        _settings: object, questions: list[str], **_kwargs: object
    ) -> ToolResult:
        calls.append(questions)
        return ToolResult(
            '{"skill":"Python"}',
            "example:free",
            fallback_reason="backup",
        )

    def database() -> Iterator[Any]:
        yield object()

    monkeypatch.setattr(api, "plan_job_search", planner)
    monkeypatch.setattr(api, "read_database", database)
    monkeypatch.setattr(api, "count_current_jobs", lambda *_a: next(counts))
    monkeypatch.setattr(
        api,
        "current_jobs",
        lambda *_a, **_kw: [{"title": next(jobs, "later job")}],
    )

    def search(questions: list[str]) -> dict[str, object]:
        return api.assistant_search(
            api.AssistantSearchRequest(
                questions=questions, cloud_approved=True
            ),
            request(),
            uuid4(),
        )

    first = search(["Python jobs"])
    second = search(["Python jobs"])
    assert first["planning_cached"] is False
    assert second["planning_cached"] is True
    assert second["provider"] == "openrouter"
    assert second["model"] == "example:free"
    assert second["fallback_reason"] == "backup"
    assert first["total"] == 1
    assert second["total"] == 2
    assert first["jobs"] == [{"title": "first job"}]
    assert second["jobs"] == [{"title": "updated job"}]
    assert calls == [["Python jobs"]]
    search(["earlier", "Python jobs"])
    monkeypatch.setenv("CAREERSIGNAL_OPENROUTER_MODEL", "other:free")
    search(["Python jobs"])
    monkeypatch.setenv("OPENROUTER_API_KEY", "new-fake")
    search(["Python jobs"])
    assert len(calls) == 4
    clock.monotonic = lambda: 1000.0
    assert search(["Python jobs"])["planning_cached"] is False
    assert len(calls) == 5


@pytest.mark.parametrize(
    "arguments",
    ['{"role":true}', '{"title_terms":["x"]}'],
)
def test_invalid_filter_plans_are_not_cached(
    monkeypatch: pytest.MonkeyPatch, arguments: str
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    calls = 0

    def planner(*_args: object, **_kwargs: object) -> ToolResult:
        nonlocal calls
        calls += 1
        return ToolResult(arguments, "example:free")

    monkeypatch.setattr(api, "plan_job_search", planner)
    payload = api.AssistantSearchRequest(
        questions=["Python jobs"], cloud_approved=True
    )
    for _ in range(2):
        with pytest.raises(HTTPException) as error:
            api.assistant_search(payload, request(), uuid4())
        assert error.value.status_code == 503
    assert calls == 2
    assert not assistant_cache.plan_cache


def test_failed_planning_is_not_cached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    calls = 0

    def planner(*_args: object, **_kwargs: object) -> ToolResult:
        nonlocal calls
        calls += 1
        raise GenerationUnavailable("Model could not plan this search")

    monkeypatch.setattr(api, "plan_job_search", planner)
    payload = api.AssistantSearchRequest(
        questions=["Python jobs"], cloud_approved=True
    )
    for _ in range(2):
        with pytest.raises(HTTPException) as error:
            api.assistant_search(payload, request(), uuid4())
        assert error.value.status_code == 503
    assert calls == 2
    assert not assistant_cache.plan_cache


def test_search_keeps_applicant_eligibility_separate_from_location(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    monkeypatch.setattr(
        api,
        "plan_job_search",
        lambda *_args, **_kwargs: ToolResult(
            '{"skill":"Python","eligibility":"Greece","work_policy":"remote"}',
            "example:free",
        ),
    )
    captured: list[JobFilters] = []

    def database() -> Iterator[Any]:
        yield object()

    def count(_database: object, filters: JobFilters) -> int:
        captured.append(filters)
        return 1

    monkeypatch.setattr(api, "read_database", database)
    monkeypatch.setattr(api, "count_current_jobs", count)
    monkeypatch.setattr(api, "current_jobs", lambda *_a, **_kw: [])
    result = api.assistant_search(
        api.AssistantSearchRequest(
            questions=["remote Python jobs in Greece"], cloud_approved=True
        ),
        request(),
        uuid4(),
    )
    assert captured[0].eligibility == "Greece"
    assert captured[0].location == ""
    assert result["filters"] == {
        "query": "",
        "role": "",
        "skill": "Python",
        "location": "",
        "eligibility": "Greece",
        "work_policy": "remote",
        "provider": "",
        "semantic_intent": "",
        "unsupported": [],
    }


def test_search_matches_candidate_titles_with_consent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    calls: list[object] = []

    def planner(*_args: object, **kwargs: object) -> ToolResult:
        calls.append(kwargs.get("titles"))
        if "titles" in kwargs:
            return ToolResult('{"selected":[0]}', "example:free")
        return ToolResult(
            '{"role":"developer","skill":"Python","eligibility":"USA",'
            '"work_policy":"remote"}',
            "example:free",
        )

    monkeypatch.setattr(api, "plan_job_search", planner)
    monkeypatch.setattr(
        api,
        "candidate_job_titles",
        lambda *_args, **_kwargs: [
            "senior fullstack engineer",
            "product manager",
        ],
    )
    captured: list[JobFilters] = []

    def database() -> Iterator[Any]:
        yield object()

    def count(_database: object, filters: JobFilters) -> int:
        captured.append(filters)
        return 2

    monkeypatch.setattr(api, "read_database", database)
    monkeypatch.setattr(api, "count_current_jobs", count)
    monkeypatch.setattr(api, "current_jobs", lambda *_args, **_kwargs: [])
    result = api.assistant_search(
        api.AssistantSearchRequest(
            questions=[
                "Remote Python developers or software engineers in USA"
            ],
            cloud_approved=True,
            title_cloud_approved=True,
        ),
        request(),
        uuid4(),
    )
    assert calls == [None, ["senior fullstack engineer", "product manager"]]
    assert captured[0].selected_titles == ["senior fullstack engineer"]
    assert captured[0].search == ""
    assert captured[0].skill == "Python"
    assert isinstance(result["filters"], dict)
    assert result["role_matching"] == {
        "candidate_count": 2,
        "selected_titles": ["senior fullstack engineer"],
        "models": [
            {
                "provider": "openrouter",
                "model": "example:free",
                "fallback_reason": None,
                "cached": False,
            }
        ],
    }
    assert result["total"] == 2


@pytest.mark.parametrize(
    ("mode", "expected_status"),
    [
        ("too_many", 422),
        ("invalid_id", 503),
        ("duplicate_id", 503),
        ("changed", 409),
    ],
)
def test_title_matching_fails_explicitly(
    monkeypatch: pytest.MonkeyPatch, mode: str, expected_status: int
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    title_calls: list[object] = []

    def planner(*_args: object, **kwargs: object) -> ToolResult:
        title_calls.append(kwargs.get("titles"))
        if "titles" not in kwargs:
            return ToolResult('{"role":"engineer"}', "example:free")
        selections = {
            "invalid_id": '{"selected":[1]}',
            "duplicate_id": '{"selected":[0,0]}',
        }
        return ToolResult(
            selections.get(mode, '{"selected":[0]}'), "example:free"
        )

    reads = 0

    def titles(*_args: object, **_kwargs: object) -> list[str]:
        nonlocal reads
        reads += 1
        if mode == "too_many":
            return [f"title {index}" for index in range(2001)]
        if mode == "changed" and reads > 1:
            return ["new title"]
        return ["fullstack engineer"]

    def database() -> Iterator[Any]:
        yield object()

    monkeypatch.setattr(api, "plan_job_search", planner)
    monkeypatch.setattr(api, "candidate_job_titles", titles)
    monkeypatch.setattr(api, "read_database", database)
    with pytest.raises(HTTPException) as error:
        api.assistant_search(
            api.AssistantSearchRequest(
                questions=["Find software engineers"],
                cloud_approved=True,
                title_cloud_approved=True,
            ),
            request(),
            uuid4(),
        )
    assert error.value.status_code == expected_status
    if mode == "too_many":
        assert title_calls == [None]


def test_should_match_and_recheck_titles_beyond_one_batch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    candidates = [f"engineer {index:04}" for index in range(1769)]
    batch_sizes: list[int] = []
    applied: list[JobFilters] = []

    def planner(*_args: object, **kwargs: object) -> ToolResult:
        batch = kwargs.get("titles")
        if batch is None:
            return ToolResult('{"role":"engineer"}', "example:free")
        assert isinstance(batch, list)
        batch_sizes.append(len(batch))
        return ToolResult('{"selected":[0]}', "example:free")

    def count(_database: object, filters: JobFilters) -> int:
        applied.append(filters)
        return 9

    monkeypatch.setattr(api, "plan_job_search", planner)
    monkeypatch.setattr(
        api,
        "candidate_job_titles",
        lambda *_args, limit, **_kwargs: candidates[:limit],
    )
    monkeypatch.setattr(api, "read_database", lambda: iter([object()]))
    monkeypatch.setattr(api, "count_current_jobs", count)
    monkeypatch.setattr(api, "current_jobs", lambda *_a, **_kw: [])

    api.assistant_search(
        api.AssistantSearchRequest(
            questions=["engineer jobs"],
            cloud_approved=True,
            title_cloud_approved=True,
        ),
        request(),
        uuid4(),
    )

    assert batch_sizes == [200] * 8 + [169]
    assert applied[0].selected_titles == candidates[::200]


def test_title_matching_accepts_200_selected_titles_in_one_batch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    batches: list[list[str]] = []
    candidates = [f"engineer {index}" for index in range(200)]

    def planner(*_args: object, **kwargs: object) -> ToolResult:
        batch = kwargs.get("titles")
        if batch is None:
            return ToolResult('{"role":"engineer"}', "example:free")
        assert isinstance(batch, list)
        batches.append(batch)
        return ToolResult(
            json.dumps({"selected": list(range(200))}), "example:free"
        )

    def database() -> Iterator[Any]:
        yield object()

    captured: list[JobFilters] = []

    def count(_database: object, filters: JobFilters) -> int:
        captured.append(filters)
        return 2

    monkeypatch.setattr(api, "plan_job_search", planner)
    monkeypatch.setattr(
        api, "candidate_job_titles", lambda *_args, **_kwargs: candidates
    )
    monkeypatch.setattr(api, "read_database", database)
    monkeypatch.setattr(api, "count_current_jobs", count)
    monkeypatch.setattr(api, "current_jobs", lambda *_args, **_kwargs: [])
    result = api.assistant_search(
        api.AssistantSearchRequest(
            questions=["Find software engineers"],
            cloud_approved=True,
            title_cloud_approved=True,
        ),
        request(),
        uuid4(),
    )
    assert [len(batch) for batch in batches] == [200]
    assert captured[0].selected_titles == candidates
    assert result["total"] == 2


def test_title_batches_bound_utf8_size_without_losing_titles() -> None:
    titles = ["é" * 150 + str(index) for index in range(100)]
    batches = list(assistant_search.title_batches(titles))
    assert len(batches) > 1
    assert all(
        sum(len(title.encode("utf-8")) for title in batch) <= 12_000
        for batch in batches
    )
    assert [title for batch in batches for title in batch] == titles
    boundary = ["x" * 300] * 40 + ["x"]
    assert [
        len(batch) for batch in assistant_search.title_batches(boundary)
    ] == [40, 1]


def test_title_cache_reuses_only_exact_inputs_and_expires(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    clock = SimpleNamespace(monotonic=lambda: 100.0)
    monkeypatch.setattr(api, "time", clock)
    monkeypatch.setattr(assistant_cache, "time", clock)
    titles = ["engineer", "manager"]
    calls: list[list[str]] = []
    plan_calls: list[bool] = []

    def planner(*_args: object, **kwargs: object) -> ToolResult:
        batch = kwargs.get("titles")
        if batch is None:
            plan_calls.append(True)
            return ToolResult('{"role":"engineer"}', "example:free")
        assert isinstance(batch, list)
        calls.append(batch)
        return ToolResult(
            '{"selected":[0]}',
            "example:free",
            fallback_reason="backup",
        )

    def database() -> Iterator[Any]:
        yield object()

    monkeypatch.setattr(api, "plan_job_search", planner)
    monkeypatch.setattr(api, "candidate_job_titles", lambda *_a, **_kw: titles)
    monkeypatch.setattr(api, "read_database", database)
    monkeypatch.setattr(api, "count_current_jobs", lambda *_a, **_kw: 1)
    monkeypatch.setattr(api, "current_jobs", lambda *_a, **_kw: [])

    def search(
        questions: list[str], consent: bool = True
    ) -> dict[str, object]:
        return api.assistant_search(
            api.AssistantSearchRequest(
                questions=questions,
                cloud_approved=True,
                title_cloud_approved=consent,
            ),
            request(),
            uuid4(),
        )

    first = search(["engineer jobs"])
    second = search(["engineer jobs"])
    assert len(calls) == 1
    assert len(plan_calls) == 1
    first_role = first["role_matching"]
    second_role = second["role_matching"]
    assert isinstance(first_role, dict) and isinstance(second_role, dict)
    assert first_role["models"][0]["cached"] is False
    assert second_role["models"][0] == {
        "provider": "openrouter",
        "model": "example:free",
        "fallback_reason": "backup",
        "cached": True,
    }
    with pytest.raises(HTTPException) as error:
        search(["engineer jobs"], consent=False)
    assert error.value.status_code == 403
    search(["earlier", "engineer jobs"])
    titles[:] = ["engineer", "designer"]
    changed = search(["engineer jobs"])
    assert changed["planning_cached"] is True
    assert len(plan_calls) == 2
    monkeypatch.setenv("CAREERSIGNAL_OPENROUTER_MODEL", "other:free")
    search(["engineer jobs"])
    assert len(calls) == 3
    clock.monotonic = lambda: 1000.0
    search(["engineer jobs"])
    assert len(calls) == 4


def test_invalid_title_selection_is_not_cached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    calls = 0

    def planner(*_args: object, **kwargs: object) -> ToolResult:
        nonlocal calls
        if "titles" not in kwargs:
            return ToolResult('{"role":"engineer"}', "example:free")
        calls += 1
        return ToolResult('{"selected":[1]}', "example:free")

    def database() -> Iterator[Any]:
        yield object()

    monkeypatch.setattr(api, "plan_job_search", planner)
    monkeypatch.setattr(
        api, "candidate_job_titles", lambda *_a, **_kw: ["engineer"]
    )
    monkeypatch.setattr(api, "read_database", database)
    payload = api.AssistantSearchRequest(
        questions=["engineer jobs"],
        cloud_approved=True,
        title_cloud_approved=True,
    )
    for _ in range(2):
        with pytest.raises(HTTPException) as error:
            api.assistant_search(payload, request(), uuid4())
        assert error.value.status_code == 503
    assert calls == 2


def test_title_cache_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        assistant_cache, "time", SimpleNamespace(monotonic=lambda: 0.0)
    )
    entry = assistant_cache.TitleCacheEntry(
        900.0, (0,), "provider", "model", None
    )
    for index in range(65):
        assistant_cache.put(
            assistant_cache.title_cache, str(index).encode(), entry
        )
    assert len(assistant_cache.title_cache) == 64
    assert assistant_cache.get(assistant_cache.title_cache, b"0") is None
    assert assistant_cache.get(assistant_cache.title_cache, b"64") == entry


def test_cached_titles_are_rechecked_before_counting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    calls = 0
    reads = 0

    def planner(*_args: object, **kwargs: object) -> ToolResult:
        nonlocal calls
        if "titles" not in kwargs:
            return ToolResult('{"role":"engineer"}', "example:free")
        calls += 1
        return ToolResult('{"selected":[0]}', "example:free")

    def titles(*_args: object, **_kwargs: object) -> list[str]:
        nonlocal reads
        reads += 1
        return ["changed"] if reads == 4 else ["engineer"]

    def database() -> Iterator[Any]:
        yield object()

    monkeypatch.setattr(api, "plan_job_search", planner)
    monkeypatch.setattr(api, "candidate_job_titles", titles)
    monkeypatch.setattr(api, "read_database", database)
    monkeypatch.setattr(api, "count_current_jobs", lambda *_a, **_kw: 1)
    monkeypatch.setattr(api, "current_jobs", lambda *_a, **_kw: [])
    payload = api.AssistantSearchRequest(
        questions=["engineer jobs"],
        cloud_approved=True,
        title_cloud_approved=True,
    )
    api.assistant_search(payload, request(), uuid4())
    with pytest.raises(HTTPException) as error:
        api.assistant_search(payload, request(), uuid4())
    assert error.value.status_code == 409
    assert calls == 1


def test_title_alternatives_filter_synthetic_postgres_rows() -> None:
    url = os.getenv("CAREERSIGNAL_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set CAREERSIGNAL_TEST_DATABASE_URL for PostgreSQL")
    ranked = sql.SQL("""
        WITH ranked AS (
            SELECT 1 AS rank, title, company,
                   lower(company) AS company_key,
                   lower(title) AS role_key, '' AS role_group,
                   ARRAY['Python'] AS description_skills,
                   true AS has_provider, '' AS location_text,
                   'USA' AS eligibility_text, 'remote' AS work_policy,
                   'unknown' AS seniority_key, '' AS employment_type,
                   NULL::numeric AS salary_min, NULL::numeric AS salary_max,
                   NULL::text AS salary_currency, NULL::text AS salary_period,
                   now() AS observed_at
            FROM (VALUES
                (
                    'Python Developer and Software Engineer',
                    'Example Observatory'
                ),
                ('Software Engineer', 'Example Observatory'),
                ('Product Manager', 'Example Observatory'),
                ('Observatory Engineer', 'Other Company')
            ) AS fixtures(title, company)
        )
    """)
    query = (
        ranked
        + read_models._SKILL_MATCHES
        + sql.SQL(" SELECT count(*) ")
        + read_models._FILTER_CURRENT_JOBS
    )
    filters = JobFilters(
        title_terms=["python developer", "SOFTWARE ENGINEER"],
        skill="Python",
        eligibility="USA",
        work_policy="remote",
    )
    with psycopg.connect(url) as connection:
        connection.execute("SET TRANSACTION READ ONLY")
        for selected, expected in (
            (filters, 2),
            (replace(filters, title_terms=["observatory"]), 1),
            (replace(filters, title_terms=["example observatory"]), 0),
            (
                replace(filters, title_terms=[], company_query="observatory"),
                3,
            ),
            (replace(filters, title_terms=[], company_query="other"), 1),
            (replace(filters, title_terms=[], search="observatory"), 4),
            (replace(filters, skill="React"), 0),
            (replace(filters, title_terms=[], selected_titles=[]), 0),
            (
                replace(
                    filters,
                    title_terms=[],
                    selected_titles=["software engineer"],
                ),
                1,
            ),
            (
                replace(filters, title_terms=[], selected_titles=["engineer"]),
                0,
            ),
        ):
            result = connection.execute(query, asdict(selected)).fetchone()
            assert result == (expected,), f"Failed for filters: {selected}"


def test_search_requires_separate_title_consent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    arguments = json.dumps(
        {"role": "frontend engineer", "work_policy": "remote"}
    )
    monkeypatch.setattr(
        api,
        "plan_job_search",
        lambda *_args, **_kwargs: ToolResult(arguments, "example:free"),
    )

    with pytest.raises(HTTPException) as error:
        api.assistant_search(
            api.AssistantSearchRequest(
                questions=["Find remote frontend engineering jobs"],
                cloud_approved=True,
            ),
            request(),
            uuid4(),
        )
    assert error.value.status_code == 403


def test_search_preserves_distinct_listing_location_and_eligibility(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    arguments = json.dumps(
        {
            "skill": "Python",
            "location": "France",
            "eligibility": "Greece",
            "work_policy": "remote",
        }
    )
    monkeypatch.setattr(
        api,
        "plan_job_search",
        lambda *_args, **_kwargs: ToolResult(arguments, "example:free"),
    )

    def database() -> Iterator[Any]:
        yield object()

    captured: list[JobFilters] = []
    monkeypatch.setattr(api, "read_database", database)

    def count(_database: object, filters: JobFilters) -> int:
        captured.append(filters)
        return 0

    monkeypatch.setattr(api, "count_current_jobs", count)
    monkeypatch.setattr(api, "current_jobs", lambda *_args, **_kwargs: [])

    result = api.assistant_search(
        api.AssistantSearchRequest(
            questions=[
                "Find remote Python jobs in France. "
                "Can I work from Greece? Explain your decisions."
            ],
            cloud_approved=True,
        ),
        request(),
        uuid4(),
    )

    assert captured[0].location == "France"
    assert captured[0].eligibility == "Greece"
    assert isinstance(result["filters"], dict)
    assert result["filters"]["location"] == "France"
    assert result["filters"]["eligibility"] == "Greece"


def test_search_does_not_report_unsupported_criteria_as_a_filter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    arguments = json.dumps(
        {
            "eligibility": "Greece",
            "work_policy": "remote",
            "unsupported": ["sort by employer prestige"],
        }
    )
    monkeypatch.setattr(
        api,
        "plan_job_search",
        lambda *_args, **_kwargs: ToolResult(arguments, "example:free"),
    )

    def database() -> Iterator[Any]:
        yield object()

    captured: list[JobFilters] = []
    monkeypatch.setattr(api, "read_database", database)

    def count(_database: object, filters: JobFilters) -> int:
        captured.append(filters)
        return 7

    monkeypatch.setattr(api, "count_current_jobs", count)
    monkeypatch.setattr(api, "current_jobs", lambda *_args, **_kwargs: [])

    result = api.assistant_search(
        api.AssistantSearchRequest(
            questions=[
                "I want to work from Greece to Spain. Find remote jobs"
            ],
            cloud_approved=True,
        ),
        request(),
        uuid4(),
    )

    assert captured[0].location == ""
    assert captured[0].eligibility == "Greece"
    assert captured[0].work_policy == "remote"
    assert isinstance(result["filters"], dict)
    assert result["filters"]["unsupported"] == ["sort by employer prestige"]
    assert result["total"] == 7


@pytest.mark.parametrize(
    ("questions", "model_filters"),
    [
        (
            ["Find remote Python jobs at Acme in Spain"],
            {
                "query": "Acme",
                "skill": "Python",
                "location": "Spain",
                "eligibility": "Spain",
                "work_policy": "remote",
                "provider": "jobicy",
            },
        ),
        (
            ["Find remote Python jobs in France"],
            {"skill": "Python", "work_policy": "remote"},
        ),
    ],
)
def test_search_does_not_rewrite_model_filters(
    monkeypatch: pytest.MonkeyPatch,
    questions: list[str],
    model_filters: dict[str, object],
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    arguments = json.dumps(model_filters)
    planned_questions: list[list[str]] = []

    def planner(
        _settings: object,
        received_questions: list[str],
        **_kwargs: object,
    ) -> ToolResult:
        planned_questions.append(received_questions)
        return ToolResult(arguments, "example:free")

    monkeypatch.setattr(api, "plan_job_search", planner)

    def database() -> Iterator[Any]:
        yield object()

    captured: list[JobFilters] = []
    monkeypatch.setattr(api, "read_database", database)

    def count(_database: object, filters: JobFilters) -> int:
        captured.append(filters)
        return 2

    monkeypatch.setattr(api, "count_current_jobs", count)
    monkeypatch.setattr(api, "current_jobs", lambda *_args, **_kwargs: [])

    result = api.assistant_search(
        api.AssistantSearchRequest(questions=questions, cloud_approved=True),
        request(),
        uuid4(),
    )

    expected = assistant_search.AssistantSearchFilters.model_validate(
        model_filters
    )
    assert planned_questions == [questions]
    assert captured[0] == JobFilters(
        company_query=expected.query,
        skill=expected.skill,
        location=expected.location,
        eligibility=expected.eligibility,
        work_policy=expected.work_policy,
        provider=expected.provider,
    )
    assert isinstance(result["filters"], dict)
    assert result["filters"] == expected.model_dump()


def test_search_passes_explicit_cloudflare_consent_and_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "cf-test-account")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "cf-test-token")
    monkeypatch.setenv("CAREERSIGNAL_CLOUDFLARE_FREE_PLAN_CONFIRMED", "true")
    captured: list[dict[str, object]] = []

    def planner(*_args: object, **kwargs: object) -> ToolResult:
        captured.append(kwargs)
        return ToolResult(
            "{}",
            "@cf/google/gemma-4-26b-a4b-it",
            provider="cloudflare_workers_ai",
        )

    monkeypatch.setattr(api, "plan_job_search", planner)

    def database() -> Iterator[Any]:
        yield object()

    monkeypatch.setattr(api, "read_database", database)
    monkeypatch.setattr(api, "count_current_jobs", lambda *_args: 0)
    monkeypatch.setattr(api, "current_jobs", lambda *_args, **_kwargs: [])
    result = api.assistant_search(
        api.AssistantSearchRequest(
            questions=["Python jobs"],
            cloud_approved=True,
        ),
        request(),
        uuid4(),
    )

    assert captured[0]["cloud_approved"] is True
    settings = captured[0]["cloudflare_settings"]
    assert isinstance(settings, CloudflareSettings)
    assert settings.enabled is True
    assert result["provider"] == "cloudflare_workers_ai"


@pytest.mark.parametrize("value", ["Greece\x00", "x" * 121])
def test_search_rejects_invalid_eligibility(value: str) -> None:
    with pytest.raises(ValidationError):
        assistant_search.AssistantSearchFilters(eligibility=value)


@pytest.mark.parametrize(
    "arguments",
    [
        {"role_family": "family:frontend-engineer"},
        {"provider": "another-board"},
        {"semantic_intent": "bad\x00intent"},
        {"semantic_intent": "x" * 601},
    ],
)
def test_should_reject_out_of_contract_plan(
    arguments: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        assistant_search.AssistantSearchFilters.model_validate(arguments)


def test_search_requires_origin_consent_and_supports_dry_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CAREERSIGNAL_WEB_ORIGIN", ORIGIN)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("CLOUDFLARE_ACCOUNT_ID", raising=False)
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    monkeypatch.delenv(
        "CAREERSIGNAL_CLOUDFLARE_FREE_PLAN_CONFIRMED", raising=False
    )
    with pytest.raises(ValidationError):
        api.AssistantSearchRequest.model_validate(
            {"questions": ["jobs"], "cloud_approved": False}
        )
    payload = api.AssistantSearchRequest(
        questions=["jobs"], cloud_approved=True, dry_run=True
    )
    with pytest.raises(HTTPException) as denied:
        api.assistant_search(payload, request("https://evil.example"), uuid4())
    assert denied.value.status_code == 403
    assert api.assistant_search(payload, request(), uuid4()) == {
        "dry_run": True,
        "provider": "openrouter",
    }


def test_search_rejects_unknown_tool_arguments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    monkeypatch.setenv("CAREERSIGNAL_WEB_ORIGIN", ORIGIN)
    monkeypatch.setattr(
        api,
        "plan_job_search",
        lambda *_args, **_kwargs: ToolResult(
            '{"sql":"DROP TABLE jobs"}', "fake:free"
        ),
    )
    payload = api.AssistantSearchRequest(
        questions=["jobs"], cloud_approved=True
    )
    with pytest.raises(HTTPException) as error:
        api.assistant_search(payload, request(), uuid4())
    assert error.value.status_code == 503
    assert "DROP" not in str(error.value.detail)


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("OpenRouter rate limit reached; try again later", "rate limit"),
        (
            "Cloudflare Workers AI did not return the required "
            "search tool call",
            "required search tool call",
        ),
        (
            "Cloudflare Workers AI did not return the required search tool "
            "call; OpenRouter backup is rate-limited; wait and retry.",
            "OpenRouter backup is rate-limited",
        ),
        ("secret provider body", "could not plan"),
    ],
)
def test_search_exposes_only_safe_provider_errors(
    monkeypatch: pytest.MonkeyPatch, message: str, expected: str
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
    monkeypatch.setenv("CAREERSIGNAL_WEB_ORIGIN", ORIGIN)

    def fail(*_args: object, **_kwargs: object) -> ToolResult:
        raise GenerationUnavailable(message)

    monkeypatch.setattr(api, "plan_job_search", fail)
    payload = api.AssistantSearchRequest(
        questions=["jobs"], cloud_approved=True
    )
    with pytest.raises(HTTPException) as error:
        api.assistant_search(payload, request(), uuid4())
    assert expected in str(error.value.detail)
    assert "secret provider body" not in str(error.value.detail)


def listing(title: str, **fields: object) -> dict[str, object]:
    return {
        "id": uuid4(),
        "title": title,
        "company": "Example Co",
        "display_provider_id": "jobicy",
        "location_text": "Athens",
        "eligibility_text": "Greece",
        "work_policy": "remote",
        "seniority": "unknown",
        "employment_type": "",
        "description_skills": ["React"],
        **fields,
    }


class SemanticHarness:
    """Run the real route and stages with synthetic rows and a fake model."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        plan: dict[str, object],
        rows: list[dict[str, object]],
    ) -> None:
        self.plan = plan
        self.rows = rows
        self.filters: list[JobFilters] = []
        self.evaluations: list[ListingEvaluation] = []
        self.questions: list[list[str]] = []
        self.verdict = "match"
        self.raw_judgments: str | None = None
        self.failure: Exception | None = None
        monkeypatch.setenv("OPENROUTER_API_KEY", "fake")
        monkeypatch.setattr(api, "read_database", lambda: iter([object()]))
        monkeypatch.setattr(api, "plan_job_search", self.model)
        monkeypatch.setattr(api, "current_job_evidence", self.evidence)
        monkeypatch.setattr(api, "count_current_jobs", self.count)
        monkeypatch.setattr(api, "current_jobs", lambda *_a, **_kw: [])
        monkeypatch.setattr(
            api,
            "candidate_job_titles",
            lambda *_a, **_kw: ["frontend engineer"],
        )

    def model(
        self, _settings: object, questions: list[str], **kwargs: object
    ) -> ToolResult:
        if "titles" in kwargs:
            return ToolResult('{"selected":[0]}', "example:free")
        evaluation = kwargs.get("evaluation")
        if evaluation is None:
            return ToolResult(json.dumps(self.plan), "example:free")
        assert isinstance(evaluation, ListingEvaluation)
        self.evaluations.append(evaluation)
        self.questions.append(questions)
        if self.failure:
            raise self.failure
        if self.raw_judgments is not None:
            return ToolResult(self.raw_judgments, "example:free")
        unknown = self.verdict == "insufficient_evidence"
        return ToolResult(
            json.dumps(
                {
                    "judgments": [
                        {
                            "id": item["id"],
                            "verdict": self.verdict,
                            "confidence": 0.5,
                            "rationale": "Synthetic judgment.",
                            "evidence": [] if unknown else ["title"],
                        }
                        for item in evaluation.listings
                    ]
                }
            ),
            "example:free",
        )

    def evidence(
        self, _database: object, filters: JobFilters, *, limit: int
    ) -> list[dict[str, object]]:
        self.filters.append(filters)
        return [dict(row) for row in self.rows[:limit]]

    def count(self, _database: object, filters: JobFilters) -> int:
        self.filters.append(filters)
        return len(self.rows)

    def search(
        self, question: str = "jobs", *, share_listings: bool = True
    ) -> dict[str, Any]:
        return api.assistant_search(
            api.AssistantSearchRequest(
                questions=[question],
                cloud_approved=True,
                title_cloud_approved=True,
                listing_sharing_approved=share_listings,
            ),
            request(),
            uuid4(),
        )


@pytest.mark.parametrize("fail", [False, True], ids=["success", "failure"])
def test_should_stream_search_updates_and_only_complete_validated_results(
    monkeypatch: pytest.MonkeyPatch, fail: bool
) -> None:
    import asyncio

    rows = [listing("frontend engineer")]
    harness = SemanticHarness(
        monkeypatch, {"semantic_intent": "related to AI"}, rows
    )
    if fail:
        harness.raw_judgments = "private invalid model output"
    payload = api.AssistantSearchRequest(
        questions=["AI jobs"],
        cloud_approved=True,
        listing_sharing_approved=True,
    )
    key = uuid4()

    async def exercise() -> None:
        response = api.stream_assistant_search(payload, request(), key)
        frames = [str(frame) async for frame in response.body_iterator]
        assert frames[0].startswith("event: delta\n")
        assert "Interpreting your search" in frames[0]
        assert "Evaluating listing evidence" in "".join(frames)
        if fail:
            assert frames[-1].startswith("event: error\n")
            assert '"status": 503' in frames[-1]
            assert "private invalid model output" not in "".join(frames)
            assert not any("event: complete" in frame for frame in frames)
        else:
            assert any("Synthetic judgment." in frame for frame in frames[:-1])
            assert frames[-1].startswith("event: complete\n")
            result = json.loads(frames[-1].split("data: ", 1)[1])
            assert result["total"] == 1
            assert result["semantic_evaluation"]["match_count"] == 1
        duplicate = api.stream_assistant_search(payload, request(), key)
        repeated = [str(frame) async for frame in duplicate.body_iterator]
        assert '"status": 409' in repeated[-1]
        assert "already submitted" in repeated[-1]

    asyncio.run(exercise())


def test_should_stream_a_validated_batch_before_the_next_batch_finishes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    import threading

    harness = SemanticHarness(
        monkeypatch,
        {"semantic_intent": "related to AI"},
        [listing(f"Engineer {index}") for index in range(21)],
    )
    release = threading.Event()
    original_model = harness.model

    def model(
        settings: object, questions: list[str], **kwargs: object
    ) -> ToolResult:
        if kwargs.get("evaluation") and harness.evaluations:
            assert release.wait(3), "The first batch was not streamed"
        return original_model(settings, questions, **kwargs)

    monkeypatch.setattr(api, "plan_job_search", model)

    async def exercise() -> None:
        response = api.stream_assistant_search(
            api.AssistantSearchRequest(
                questions=["AI jobs"],
                cloud_approved=True,
                listing_sharing_approved=True,
            ),
            request(),
            uuid4(),
        )
        iterator = aiter(response.body_iterator)
        try:
            while True:
                frame = str(await asyncio.wait_for(anext(iterator), 3))
                assert "event: complete" not in frame
                if "Synthetic judgment." in frame:
                    break
        finally:
            release.set()
        frames = [str(frame) async for frame in iterator]
        assert frames[-1].startswith("event: complete\n")
        assert len(harness.evaluations) == 2

    asyncio.run(exercise())


@pytest.mark.parametrize(
    ("question", "intent"),
    [
        (
            "Show me frontend engineer jobs related with AI",
            "related with AI",
        ),
        (
            "Which front-end engineering openings involve artificial "
            "intelligence work?",
            "the work involves artificial intelligence",
        ),
        (
            "frontend engineer roles at places that care about birdsong",
            "the employer cares about birdsong",
        ),
    ],
)
def test_should_judge_semantic_intent_without_filtering_on_it(
    monkeypatch: pytest.MonkeyPatch, question: str, intent: str
) -> None:
    rows = [listing("frontend engineer")]
    harness = SemanticHarness(
        monkeypatch,
        {"role": "frontend engineer", "semantic_intent": intent},
        rows,
    )

    result = harness.search(question)

    assert harness.filters[0] == JobFilters(
        selected_titles=["frontend engineer"]
    )
    assert harness.questions == [[question]]
    assert harness.evaluations[0].intent == intent
    assert result["semantic_evaluation"]["status"] == "matched"
    assert result["semantic_evaluation"]["selected_ids"] == [
        str(rows[0]["id"])
    ]
    assert result["jobs"] == [
        {k: v for k, v in rows[0].items() if k != "description_skills"}
    ]


@pytest.mark.parametrize("fails", [False, True])
def test_should_trace_semantic_search_outcome_without_any_text(
    monkeypatch: pytest.MonkeyPatch, fails: bool
) -> None:
    monkeypatch.setenv("CAREERSIGNAL_LANGFUSE_ENABLED", "true")
    monkeypatch.setenv(
        "CAREERSIGNAL_LANGFUSE_BASE_URL", "http://127.0.0.1:3000"
    )
    monkeypatch.setenv("CAREERSIGNAL_LANGFUSE_PUBLIC_KEY", "public")
    monkeypatch.setenv("CAREERSIGNAL_LANGFUSE_SECRET_KEY", "secret")
    monkeypatch.setattr(api, "trace_session_eligible", lambda *_args: True)
    exported: list[dict[str, Any]] = []

    def post(_client: object, url: str, **kwargs: Any) -> httpx.Response:
        exported.append(kwargs["json"])
        return httpx.Response(200, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.Client, "post", post)
    harness = SemanticHarness(
        monkeypatch,
        {"semantic_intent": "private birdsong intent"},
        [listing("private listing title")],
    )
    if fails:
        harness.raw_judgments = "private model output"
        with pytest.raises(HTTPException):
            harness.search("private question")
    else:
        harness.search("private question")

    # The fake model bypasses per-call export, leaving only the summary.
    [body] = exported
    span = body["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
    metadata = {
        item["key"].removeprefix("langfuse.observation.metadata."): item[
            "value"
        ]["stringValue"]
        for item in span["attributes"]
    }
    assert metadata["search_type"] == "semantic"
    assert metadata["outcome"] == ("error" if fails else "success")
    assert metadata.get("failure_category") == (
        "invalid_response" if fails else None
    )
    assert metadata.get("match_count") == (None if fails else "1")
    assert "private" not in json.dumps(exported)


def test_should_apply_required_skill_without_semantic_evaluation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = SemanticHarness(
        monkeypatch,
        {"role": "frontend", "skill": "react"},
        [listing("frontend engineer")],
    )

    result = harness.search(
        "Show me frontend jobs requiring React", share_listings=False
    )

    assert harness.filters[0].skill == "React"
    assert harness.evaluations == []
    assert result["semantic_evaluation"] is None


def test_should_judge_an_untracked_skill_instead_of_filtering_on_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = SemanticHarness(
        monkeypatch,
        {"skill": "Basket weaving"},
        [listing("engineer")],
    )

    result = harness.search("jobs requiring basket weaving")

    assert harness.filters[0].skill == ""
    assert result["semantic_evaluation"]["intent"] == (
        "Required skill: Basket weaving"
    )


def test_should_apply_explicit_constraints_before_semantic_evaluation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = SemanticHarness(
        monkeypatch,
        {
            "query": "Example Co",
            "location": "Athens",
            "eligibility": "Greece",
            "work_policy": "hybrid",
            "provider": "jobicy",
            "semantic_intent": "calm culture",
        },
        [listing("engineer")],
    )

    harness.search()

    assert harness.filters[0] == JobFilters(
        company_query="Example Co",
        location="Athens",
        eligibility="Greece",
        work_policy="hybrid",
        provider="jobicy",
    )


@pytest.mark.parametrize(
    ("rows", "verdict", "status", "calls"),
    [
        (2, "insufficient_evidence", "insufficient_evidence", 1),
        (2, "no_match", "no_match", 1),
        (0, "match", "no_candidates", 0),
    ],
)
def test_should_report_evidence_state_without_a_false_zero(
    monkeypatch: pytest.MonkeyPatch,
    rows: int,
    verdict: str,
    status: str,
    calls: int,
) -> None:
    harness = SemanticHarness(
        monkeypatch,
        {"semantic_intent": "quiet office"},
        [listing("engineer") for _ in range(rows)],
    )
    harness.verdict = verdict

    result = harness.search()

    evaluation = result["semantic_evaluation"]
    assert evaluation["status"] == status
    assert evaluation["match_count"] == 0
    assert result["total"] == rows
    assert len(result["jobs"]) == (
        rows if verdict == "insufficient_evidence" else 0
    )
    assert len(harness.evaluations) == calls


def test_should_evaluate_every_candidate_in_bounded_batches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [listing(f"engineer {index}") for index in range(45)]
    harness = SemanticHarness(
        monkeypatch, {"semantic_intent": "quiet office"}, rows
    )

    result = harness.search()

    assert [len(e.listings) for e in harness.evaluations] == [20, 20, 5]
    assert result["semantic_evaluation"]["match_count"] == 45
    assert result["total"] == 45
    assert len(result["jobs"]) == 10


def test_should_bound_and_sanitize_listing_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = SemanticHarness(
        monkeypatch,
        {"semantic_intent": "quiet office"},
        [
            listing("engineer\x00\n" + "x" * 400),
            listing("engineer", display_provider_id="remote-ok"),
        ],
    )

    harness.search()

    full, title_only = harness.evaluations[0].listings
    assert full["title"] == ("engineer " + "x" * 400)[:300]
    assert set(full) == {
        "id",
        "title",
        "company",
        "location",
        "work_policy",
        "eligibility",
        "skills",
    }
    assert title_only == {"id": 1, "title": "engineer"}


def judgment(**changes: object) -> dict[str, object]:
    return {
        "id": 0,
        "verdict": "match",
        "confidence": 0.9,
        "rationale": "Synthetic judgment.",
        "evidence": ["title"],
        **changes,
    }


@pytest.mark.parametrize(
    "arguments",
    [
        "not json",
        json.dumps({"judgments": []}),
        json.dumps({"judgments": [judgment(id=7)]}),
        json.dumps({"judgments": [judgment(), judgment()]}),
        json.dumps({"judgments": [judgment(confidence=1.5)]}),
        json.dumps({"judgments": [judgment(verdict="maybe")]}),
        json.dumps({"judgments": [judgment(evidence=[])]}),
        json.dumps({"judgments": [judgment(evidence=["seniority"])]}),
        json.dumps({"judgments": [judgment(title="Overwritten")]}),
    ],
)
def test_should_reject_invalid_listing_judgments(
    monkeypatch: pytest.MonkeyPatch, arguments: str
) -> None:
    harness = SemanticHarness(
        monkeypatch,
        {"semantic_intent": "quiet office"},
        [listing("engineer")],
    )
    harness.raw_judgments = arguments

    with pytest.raises(HTTPException) as error:
        harness.search()

    assert error.value.status_code == 503


def test_should_require_consent_before_reading_or_sharing_listings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = SemanticHarness(
        monkeypatch,
        {"semantic_intent": "quiet office"},
        [listing("engineer")],
    )

    with pytest.raises(HTTPException) as error:
        harness.search(share_listings=False)

    assert error.value.status_code == 403
    assert harness.filters == []
    assert harness.evaluations == []


def test_should_hide_provider_details_when_evaluation_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = SemanticHarness(
        monkeypatch,
        {"semantic_intent": "quiet office"},
        [listing("engineer")],
    )
    harness.failure = GenerationUnavailable("secret provider body")

    with pytest.raises(HTTPException) as error:
        harness.search()

    assert error.value.status_code == 503
    assert "secret" not in str(error.value.detail)


def test_should_reject_too_many_listings_before_any_evaluation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = SemanticHarness(
        monkeypatch,
        {"semantic_intent": "quiet office"},
        [listing("engineer") for _ in range(201)],
    )

    with pytest.raises(HTTPException) as error:
        harness.search()

    assert error.value.status_code == 422
    assert harness.evaluations == []


def test_should_reject_judgments_when_listings_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = SemanticHarness(
        monkeypatch,
        {"semantic_intent": "quiet office"},
        [listing("engineer")],
    )

    def model(*args: Any, **kwargs: Any) -> ToolResult:
        result = harness.model(*args, **kwargs)
        if "evaluation" in kwargs:
            harness.rows = [listing("replacement")]
        return result

    monkeypatch.setattr(api, "plan_job_search", model)

    with pytest.raises(HTTPException) as error:
        harness.search()

    assert error.value.status_code == 409
