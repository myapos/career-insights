"""Synthetic, offline checks for the local observability privacy boundary."""

import json
from collections.abc import Iterator
from unittest.mock import patch

import httpx
import pytest

from careersignal.ai_observability import (
    authenticated_trace,
    emit_model_call_trace,
    local_langfuse_settings,
    search_trace,
    synthetic_evaluation_trace,
)


@pytest.fixture
def tracing_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CAREERSIGNAL_LANGFUSE_ENABLED", "true")
    monkeypatch.setenv(
        "CAREERSIGNAL_LANGFUSE_BASE_URL", "http://127.0.0.1:3000"
    )
    monkeypatch.setenv("CAREERSIGNAL_LANGFUSE_PUBLIC_KEY", "public-key")
    monkeypatch.setenv("CAREERSIGNAL_LANGFUSE_SECRET_KEY", "secret-key")


def _emit() -> None:
    emit_model_call_trace(
        workflow="cover_letter",
        provider="ollama",
        model="example:model",
        started_ns=123,
        outcome="success",
        synthetic_input={"question": "private-test-input"},
        synthetic_output="private-test-output",
    )


def test_should_not_export_signed_out_or_unscoped_calls(
    tracing_environment: None,
) -> None:
    with patch("httpx.Client.post") as post:
        _emit()
        with authenticated_trace(False):
            _emit()
        post.assert_not_called()


def test_should_exclude_real_content_even_when_synthetic_content_is_enabled(
    tracing_environment: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CAREERSIGNAL_LANGFUSE_SYNTHETIC_CONTENT", "true")
    with patch("httpx.Client.post") as post, authenticated_trace(True):
        _emit()
    payload = json.dumps(post.call_args.kwargs["json"])
    assert "private-test-input" not in payload
    assert "private-test-output" not in payload
    assert "ollama" in payload and "example:model" in payload


def test_should_include_only_explicitly_enabled_synthetic_content(
    tracing_environment: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with patch("httpx.Client.post") as post, synthetic_evaluation_trace():
        _emit()
        assert "private-test-input" not in json.dumps(
            post.call_args.kwargs["json"]
        )
        monkeypatch.setenv("CAREERSIGNAL_LANGFUSE_SYNTHETIC_CONTENT", "true")
        _emit()
        assert "private-test-input" in json.dumps(
            post.call_args.kwargs["json"]
        )
    with patch("httpx.Client.post") as post:
        _emit()
        post.assert_not_called()


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com",
        "http://127.0.0.1.evil",
        "http://user@localhost",
        "http://localhost/path",
        "https://localhost",
    ],
)
def test_should_reject_nonlocal_or_ambiguous_destinations(url: str) -> None:
    assert (
        local_langfuse_settings(
            {
                "CAREERSIGNAL_LANGFUSE_ENABLED": "true",
                "CAREERSIGNAL_LANGFUSE_BASE_URL": url,
                "CAREERSIGNAL_LANGFUSE_PUBLIC_KEY": "key",
                "CAREERSIGNAL_LANGFUSE_SECRET_KEY": "secret",
            }
        )
        is None
    )


def test_should_ignore_transport_failure(
    tracing_environment: None,
) -> None:
    with patch(
        "httpx.Client.post", side_effect=httpx.ConnectError("private error")
    ):
        with authenticated_trace(True):
            _emit()


def test_should_record_only_safe_failure_category(
    tracing_environment: None,
) -> None:
    with patch("httpx.Client.post") as post, authenticated_trace(True):
        emit_model_call_trace(
            workflow="assistant_search",
            provider="openrouter",
            model=None,
            started_ns=123,
            outcome="error",
            failure_reason="private error detail",
            attempted_provider="cloudflare_workers_ai",
            fallback=True,
        )
    payload = json.dumps(post.call_args.kwargs["json"])
    assert "private error detail" not in payload
    assert "unavailable" in payload
    assert "cloudflare_workers_ai" in payload


def test_should_isolate_synthetic_scope_from_real_scope(
    tracing_environment: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CAREERSIGNAL_LANGFUSE_SYNTHETIC_CONTENT", "true")
    with patch("httpx.Client.post") as post, synthetic_evaluation_trace():
        with authenticated_trace(True):
            _emit()
            assert "private-test-input" not in json.dumps(
                post.call_args.kwargs["json"]
            )
        _emit()
        assert "private-test-input" in json.dumps(
            post.call_args.kwargs["json"]
        )


def test_should_never_raise_exporter_errors(tracing_environment: None) -> None:
    with patch("httpx.Client.post", side_effect=RuntimeError("failure")):
        with authenticated_trace(True):
            _emit()


def test_should_preserve_real_trace_context_for_stream_worker(
    tracing_environment: None,
) -> None:
    from contextvars import copy_context

    with patch("httpx.Client.post") as post, authenticated_trace(True):
        worker_context = copy_context()
        worker_context.run(_emit)
    payload = json.dumps(post.call_args.kwargs["json"])
    assert "private-test-input" not in payload


def test_should_disable_tracing_for_deleted_accounts_and_database_failures(
    tracing_environment: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import MagicMock
    from uuid import uuid4

    from careersignal import company_research_api

    monkeypatch.setattr(
        company_research_api, "session_account_id", lambda *args: uuid4()
    )
    monkeypatch.setattr(
        company_research_api, "account_exists", lambda *args: False
    )
    request = MagicMock()

    def unavailable() -> Iterator[company_research_api.Database]:
        raise RuntimeError("database failure")
        yield MagicMock()

    assert not company_research_api.trace_session_eligible(
        request,
        lambda: None,
        unavailable,
    )

    def deleted() -> Iterator[company_research_api.Database]:
        yield MagicMock()

    assert not company_research_api.trace_session_eligible(
        request,
        lambda: None,
        deleted,
    )


def test_should_trace_only_existing_signed_in_account(
    tracing_environment: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import MagicMock
    from uuid import uuid4

    from careersignal import company_research_api

    account_id = uuid4()
    request = MagicMock()
    calls: list[object] = []

    def database() -> Iterator[company_research_api.Database]:
        calls.append("opened")
        yield MagicMock()

    monkeypatch.setattr(
        company_research_api, "session_account_id", lambda *args: None
    )
    assert not company_research_api.trace_session_eligible(
        request, lambda: None, database
    )
    assert calls == []
    monkeypatch.setattr(
        company_research_api, "session_account_id", lambda *args: account_id
    )
    monkeypatch.setattr(
        company_research_api, "account_exists", lambda *args: True
    )
    assert company_research_api.trace_session_eligible(
        request, lambda: None, database
    )
    assert calls == ["opened"]


def test_should_attribute_fallback_to_attempted_and_actual_providers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from careersignal import llm_gateway

    monkeypatch.setattr(
        llm_gateway,
        "_plan_job_search_untraced",
        lambda *args, **kwargs: llm_gateway.ToolResult(
            "{}", "example:model", "fallback", provider="openrouter"
        ),
    )
    with patch.object(llm_gateway, "emit_model_call_trace") as emit:
        with httpx.Client() as client:
            llm_gateway.plan_job_search(
                llm_gateway.OpenRouterSettings("key", "model", True),
                ["fictional question"],
                client=client,
                cloud_approved=True,
                cloudflare_settings=llm_gateway.CloudflareSettings(
                    "account", "token", True
                ),
            )
    assert (
        emit.call_args.kwargs["attempted_provider"] == "cloudflare_workers_ai"
    )
    assert emit.call_args.kwargs["provider"] == "openrouter"
    assert emit.call_args.kwargs["fallback"] is True


def test_should_log_http_export_failure_once_without_sensitive_content(
    tracing_environment: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from careersignal import ai_observability

    monkeypatch.setattr(ai_observability, "_last_warning_at", None)
    request = httpx.Request("POST", "http://127.0.0.1:3000/api")
    response = httpx.Response(
        503, request=request, text="private-response secret-key"
    )
    with patch("httpx.Client.post", return_value=response):
        with authenticated_trace(True):
            _emit()
            _emit()
    records = [
        record
        for record in caplog.records
        if record.name == "careersignal.ai_observability"
    ]
    assert len(records) == 1
    assert records[0].getMessage() == (
        "langfuse_export_failed category=http_error"
    )
    assert "private-response" not in caplog.text
    assert "secret-key" not in caplog.text
    assert "private-test-input" not in caplog.text


def test_should_group_model_calls_under_one_search_summary(
    tracing_environment: None,
) -> None:
    with patch("httpx.Client.post") as post, authenticated_trace(True):
        with search_trace({}) as search:
            _emit()
            _emit()
            search.planned(False)
        _emit()

    spans = [
        call.kwargs["json"]["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
        for call in post.call_args_list
    ]
    first, second, summary, outside = spans
    assert first["traceId"] == second["traceId"] == summary["traceId"]
    assert first["parentSpanId"] == second["parentSpanId"] == summary["spanId"]
    assert "parentSpanId" not in summary
    assert outside["traceId"] != summary["traceId"]
    attributes = json.dumps(summary["attributes"])
    assert '"stringValue": "structured"' in attributes
    assert {
        "key": "langfuse.observation.metadata.model_calls",
        "value": {"stringValue": "2"},
    } in summary["attributes"]


def test_should_not_export_signed_out_search_summaries(
    tracing_environment: None,
) -> None:
    with patch("httpx.Client.post") as post, authenticated_trace(False):
        with search_trace({}):
            pass
    post.assert_not_called()


def test_should_report_transport_and_internal_errors_without_exception_text(
    tracing_environment: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from careersignal import ai_observability

    for error, category in (
        (httpx.ConnectError("private transport"), "transport_error"),
        (RuntimeError("private internal"), "internal_error"),
    ):
        monkeypatch.setattr(ai_observability, "_last_warning_at", None)
        with patch("httpx.Client.post", side_effect=error):
            with authenticated_trace(True):
                _emit()
        assert f"category={category}" in caplog.text
    assert "private transport" not in caplog.text
    assert "private internal" not in caplog.text
