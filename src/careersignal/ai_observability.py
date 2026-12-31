"""Opt-in, local-only, bounded model-call trace export.

Only explicitly scoped synthetic evaluations may include content. Real requests
must enter a separate authenticated scope and never export input or output.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import threading
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

_Mode = Literal["off", "real", "synthetic"]
_mode: ContextVar[_Mode] = ContextVar("model_call_trace_mode", default="off")
_SEARCH_TRACE_NAME = "job_search"
_SEARCH_COUNTS = (
    "candidate_count",
    "match_count",
    "no_match_count",
    "insufficient_count",
)


class SearchTrace:
    """Collect text-free facts about one assistant search."""

    def __init__(self) -> None:
        self.trace_id = uuid4().hex
        self.span_id = uuid4().hex[:16]
        self.model_calls = 0
        self.metadata: dict[str, str] = {"search_type": "unknown"}

    def planned(self, semantic: bool) -> None:
        self.metadata["search_type"] = "semantic" if semantic else "structured"

    def completed(self, result: Mapping[str, object]) -> None:
        """Copy only statuses, flags, and counts; never result text."""
        self.metadata["role_matching"] = str(
            result.get("role_matching") is not None
        ).lower()
        self.metadata["planning_cached"] = str(
            result.get("planning_cached") is True
        ).lower()
        evaluation = result.get("semantic_evaluation")
        if not isinstance(evaluation, Mapping):
            return
        status = evaluation.get("status")
        if status in {
            "matched",
            "no_match",
            "insufficient_evidence",
            "no_candidates",
        }:
            self.metadata["evaluation_status"] = str(status)
        for name in _SEARCH_COUNTS:
            value = evaluation.get(name)
            if type(value) is int and value >= 0:
                self.metadata[name] = str(value)


_search: ContextVar[SearchTrace | None] = ContextVar(
    "assistant_search_trace", default=None
)
_logger = logging.getLogger("careersignal.ai_observability")
_warning_lock = threading.Lock()
_last_warning_at: float | None = None


def _warn_export_failure(category: str) -> None:
    """Rate-limit a fixed diagnostic; never log exception or response text."""
    global _last_warning_at
    try:
        now = time.monotonic()
        with _warning_lock:
            if _last_warning_at is not None and now - _last_warning_at < 60:
                return
            _last_warning_at = now
        _logger.warning("langfuse_export_failed category=%s", category)
    except Exception:
        # Logging failure must not change model behavior either.
        pass


@contextmanager
def authenticated_trace(enabled: bool) -> Iterator[None]:
    """Permit metadata only for an authenticated application operation."""
    token = _mode.set("real" if enabled else "off")
    try:
        yield
    finally:
        _mode.reset(token)


@contextmanager
def synthetic_evaluation_trace() -> Iterator[None]:
    """Scope known synthetic evaluation calls; never use for user requests."""
    token = _mode.set("synthetic")
    try:
        yield
    finally:
        _mode.reset(token)


def synthetic_content_enabled() -> bool:
    """Only a deliberately scoped evaluation may collect synthetic content."""
    return (
        _mode.get() == "synthetic"
        and os.getenv("CAREERSIGNAL_LANGFUSE_SYNTHETIC_CONTENT", "").lower()
        == "true"
    )


def local_langfuse_settings(
    environ: Mapping[str, str],
) -> tuple[str, str, str] | None:
    """Reject non-loopback, redirected, or malformed destinations."""
    if environ.get("CAREERSIGNAL_LANGFUSE_ENABLED", "").lower() != "true":
        return None
    url = environ.get("CAREERSIGNAL_LANGFUSE_BASE_URL", "").strip()
    public = environ.get("CAREERSIGNAL_LANGFUSE_PUBLIC_KEY", "").strip()
    secret = environ.get("CAREERSIGNAL_LANGFUSE_SECRET_KEY", "").strip()
    try:
        parsed = urlsplit(url)
        if (
            parsed.scheme != "http"
            or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
            or not public
            or not secret
        ):
            return None
        _ = parsed.port
    except ValueError:
        return None
    return url.rstrip("/"), public, secret


def _safe_model(model: str | None) -> str:
    if model and re.fullmatch(r"[A-Za-z0-9_./:@+\-]{1,200}", model):
        return model
    return "unknown"


def _emit_model_call_trace(
    *,
    workflow: Literal[
        "assistant_search",
        "title_selection",
        "listing_evaluation",
        "company_research",
        "cover_letter",
    ],
    provider: str | None,
    model: str | None,
    started_ns: int,
    outcome: Literal["success", "error"],
    fallback: bool = False,
    failure_reason: str | None = None,
    attempted_provider: str | None = None,
    usage: Mapping[str, int] | None = None,
    synthetic_input: object = None,
    synthetic_output: object = None,
) -> None:
    """Export only a fixed metadata allowlist; never export exceptions."""
    mode = _mode.get()
    if mode == "off":
        return
    settings = local_langfuse_settings(os.environ)
    if settings is None:
        return
    safe_provider = (
        provider
        if provider in {"ollama", "openrouter", "cloudflare_workers_ai"}
        else "unknown"
    )
    attributes: dict[str, str] = {
        "langfuse.observation.type": "generation",
        "langfuse.trace.name": workflow,
        "langfuse.observation.model.name": _safe_model(model),
        "langfuse.observation.metadata.provider": safe_provider,
        "langfuse.observation.metadata.outcome": outcome,
        "langfuse.observation.metadata.fallback": str(fallback).lower(),
        "langfuse.observation.metadata.source": mode,
    }
    if usage:
        safe_usage = {
            key: value
            for key, value in usage.items()
            if key in {"prompt_tokens", "completion_tokens", "total_tokens"}
            and isinstance(value, int)
            and not isinstance(value, bool)
            and 0 <= value <= 2**31 - 1
        }
        if safe_usage:
            attributes["langfuse.observation.usage_details"] = json.dumps(
                safe_usage
            )
    if attempted_provider in {"ollama", "openrouter", "cloudflare_workers_ai"}:
        attributes["langfuse.observation.metadata.attempted_provider"] = (
            attempted_provider
        )
    if outcome == "error":
        attributes["langfuse.observation.metadata.failure_category"] = (
            failure_reason
            if failure_reason
            in {"rate_limit", "invalid_tool_call", "fallback_failed"}
            else "unavailable"
        )
    if (
        mode == "synthetic"
        and os.getenv("CAREERSIGNAL_LANGFUSE_SYNTHETIC_CONTENT", "").lower()
        == "true"
    ):
        for name, value in (
            ("input", synthetic_input),
            ("output", synthetic_output),
        ):
            if value is not None:
                try:
                    encoded = json.dumps(value, ensure_ascii=True)
                    if len(encoded) <= 16000:
                        attributes[f"langfuse.observation.{name}"] = encoded
                except (TypeError, ValueError):
                    pass
    search = _search.get()
    ids = {"traceId": uuid4().hex, "spanId": uuid4().hex[:16]}
    if search is not None:
        attributes["langfuse.trace.name"] = _SEARCH_TRACE_NAME
        ids["traceId"] = search.trace_id
        ids["parentSpanId"] = search.span_id
    _post_span(settings, workflow, ids, started_ns, attributes)


def _post_span(
    settings: tuple[str, str, str],
    name: str,
    ids: Mapping[str, str],
    started_ns: int,
    attributes: dict[str, str],
) -> None:
    base_url, public, secret = settings
    revision = os.getenv("CAREERSIGNAL_CODE_REVISION", "")
    if re.fullmatch(r"[0-9a-f]{40}", revision):
        attributes["langfuse.version"] = revision
    span = {
        **ids,
        "name": name,
        "kind": 1,
        "startTimeUnixNano": str(started_ns),
        "endTimeUnixNano": str(time.time_ns()),
        "attributes": [
            {"key": key, "value": {"stringValue": value}}
            for key, value in attributes.items()
        ],
    }
    body = {"resourceSpans": [{"scopeSpans": [{"spans": [span]}]}]}
    token = base64.b64encode(f"{public}:{secret}".encode()).decode()
    with httpx.Client(
        timeout=0.5, follow_redirects=False, trust_env=False
    ) as client:
        response = client.post(
            f"{base_url}/api/public/otel/v1/traces",
            json=body,
            headers={
                "Authorization": f"Basic {token}",
                "x-langfuse-ingestion-version": "4",
            },
        )
        response.raise_for_status()


def emit_model_call_trace(
    *,
    workflow: Literal[
        "assistant_search",
        "title_selection",
        "listing_evaluation",
        "company_research",
        "cover_letter",
    ],
    provider: str | None,
    model: str | None,
    started_ns: int,
    outcome: Literal["success", "error"],
    fallback: bool = False,
    failure_reason: str | None = None,
    attempted_provider: str | None = None,
    usage: Mapping[str, int] | None = None,
    synthetic_input: object = None,
    synthetic_output: object = None,
) -> None:
    """Never let instrumentation failures change the underlying operation."""
    search = _search.get()
    if search is not None:
        search.model_calls += 1
    try:
        _emit_model_call_trace(
            workflow=workflow,
            provider=provider,
            model=model,
            started_ns=started_ns,
            outcome=outcome,
            fallback=fallback,
            failure_reason=failure_reason,
            attempted_provider=attempted_provider,
            usage=usage,
            synthetic_input=synthetic_input,
            synthetic_output=synthetic_output,
        )
    except httpx.HTTPStatusError:
        _warn_export_failure("http_error")
    except httpx.HTTPError:
        _warn_export_failure("transport_error")
    except Exception:
        _warn_export_failure("internal_error")


def _emit_search_trace(
    search: SearchTrace, started_ns: int, failure: str | None
) -> None:
    mode = _mode.get()
    if mode == "off":
        return
    settings = local_langfuse_settings(os.environ)
    if settings is None:
        return
    metadata = {
        **search.metadata,
        "source": mode,
        "model_calls": str(search.model_calls),
        "outcome": "success" if failure is None else "error",
    }
    if failure is not None:
        metadata["failure_category"] = failure
    attributes = {
        "langfuse.observation.type": "span",
        "langfuse.trace.name": _SEARCH_TRACE_NAME,
        **{
            f"langfuse.observation.metadata.{key}": value
            for key, value in metadata.items()
        },
    }
    _post_span(
        settings,
        _SEARCH_TRACE_NAME,
        {"traceId": search.trace_id, "spanId": search.span_id},
        started_ns,
        attributes,
    )


@contextmanager
def search_trace(
    failure_categories: Mapping[type[Exception], str],
) -> Iterator[SearchTrace]:
    """Group one search's model calls under a metadata-only summary."""
    search = SearchTrace()
    token = _search.set(search)
    started = time.time_ns()
    failure: str | None = None
    try:
        yield search
    except Exception as error:
        failure = failure_categories.get(type(error), "other")
        raise
    finally:
        _search.reset(token)
        try:
            _emit_search_trace(search, started, failure)
        except httpx.HTTPStatusError:
            _warn_export_failure("http_error")
        except httpx.HTTPError:
            _warn_export_failure("transport_error")
        except Exception:
            _warn_export_failure("internal_error")
