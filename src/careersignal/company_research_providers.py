"""Bounded provider adapters with opt-in live application wiring."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import socket
import threading
from _thread import RLock
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, TypeVar, cast
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from careersignal.company_research import (
    CompanyResearchService,
    GenerationPort,
    ProviderUnavailable,
    RetrievedEvidence,
    SearchSource,
)
from careersignal.company_research_retrieval import validate_source_url

ProviderName = Literal["tavily", "exa"]
AuditMode = Literal["dry_run", "live"]
AuditOutcome = Literal["succeeded", "failed", "dry_run", "idempotent_replay"]
MAX_RESPONSE_BYTES = 1_000_000
MAX_RESULTS = 5
MAX_EXCERPT_CHARS = 20_000
MAX_SNIPPET_CHARS = 5_000
MAX_URL_CHARS = 2048
MAX_TITLE_CHARS = 500
ENDPOINTS: dict[ProviderName, str] = {
    "tavily": "https://api.tavily.com",
    "exa": "https://api.exa.ai",
}
T = TypeVar("T")


@dataclass(frozen=True)
class ExternalCallAuditEvent:
    """Sanitized record for one provider operation or idempotent replay."""

    audit_id: str
    timestamp_utc: str
    session_id: str
    operation_key: str
    provider: ProviderName
    endpoint: str
    target_hosts: tuple[str, ...]
    mode: AuditMode
    outcome: AuditOutcome
    credits_used: float | int | None

    def public(self) -> dict[str, object]:
        return {
            "audit_id": self.audit_id,
            "timestamp_utc": self.timestamp_utc,
            "session_id": self.session_id,
            "operation_key": self.operation_key,
            "provider": self.provider,
            "endpoint": self.endpoint,
            "target_hosts": list(self.target_hosts),
            "mode": self.mode,
            "outcome": self.outcome,
            "credits_used": self.credits_used,
        }


def _permitted_url(url: str) -> bool:
    if len(url) > MAX_URL_CHARS or any(
        ord(char) < 33 or ord(char) == 127 for char in url
    ):
        return False
    try:
        parts = urlsplit(url)
        host = parts.hostname
        if (
            parts.scheme != "https"
            or parts.username is not None
            or parts.password is not None
            or parts.port not in (None, 443)
            or host is None
            or parts.fragment
            or len(host) > 253
        ):
            return False
        labels = host.split(".")
        if len(labels) < 2 or any(
            not label
            or len(label) > 63
            or not label.isascii()
            or label.startswith("-")
            or label.endswith("-")
            or any(not (char.isalnum() or char == "-") for char in label)
            for label in labels
        ):
            return False
        try:
            ipaddress.ip_address(host)
        except ValueError:
            return "." in host and not host.endswith(".localhost")
        return False
    except ValueError:
        return False


class CompanyResearchProvider:
    """Search and retrieve via one provider with explicit source approval.

    Dry-run is the default. Successful responses and audit events are scoped
    to one in-memory research session and removed with that session.
    """

    def __init__(
        self,
        *,
        provider: ProviderName,
        api_key: str,
        client: httpx.Client,
        dry_run: bool = True,
        resolver: object = socket,
    ) -> None:
        if provider not in ENDPOINTS:
            raise ValueError("Unknown company research provider.")
        if not dry_run and not api_key:
            raise ValueError("A live provider key is required.")
        self.provider = provider
        self._api_key = api_key
        self._client = client
        self._dry_run = dry_run
        self._resolver = resolver
        self._lock = threading.RLock()
        self._session_locks: dict[str, tuple[RLock, int]] = {}
        self._successes: dict[tuple[str, str], object] = {}
        self._audit_events: dict[str, list[ExternalCallAuditEvent]] = {}

    def _post(
        self, endpoint: str, payload: dict[str, object]
    ) -> tuple[dict[str, object], float | int | None]:
        if self._dry_run:
            raise ProviderUnavailable(
                "Provider dry-run is enabled; no request was sent."
            )
        headers = (
            {"Authorization": f"Bearer {self._api_key}"}
            if self.provider == "tavily"
            else {"x-api-key": self._api_key}
        )
        headers["Accept"] = "application/json"
        headers["Accept-Encoding"] = "identity"
        try:
            with self._client.stream(
                "POST",
                ENDPOINTS[self.provider] + endpoint,
                headers=headers,
                json=payload,
                timeout=httpx.Timeout(15.0, connect=5.0),
                follow_redirects=False,
            ) as response:
                if response.status_code != 200:
                    raise ProviderUnavailable(
                        f"{self.provider} returned HTTP "
                        f"{response.status_code}."
                    )
                content_type = response.headers.get("content-type", "")
                if content_type.split(";", 1)[0].strip() != "application/json":
                    raise ProviderUnavailable(
                        f"{self.provider} returned an invalid content type."
                    )
                if response.headers.get("content-encoding", "identity") != (
                    "identity"
                ):
                    raise ProviderUnavailable(
                        f"{self.provider} returned an unsupported encoding."
                    )
                content = bytearray()
                for chunk in response.iter_bytes():
                    content.extend(chunk)
                    if len(content) > MAX_RESPONSE_BYTES:
                        raise ProviderUnavailable(
                            f"{self.provider} response exceeded "
                            "the size limit."
                        )
        except httpx.HTTPError:
            raise ProviderUnavailable(
                f"{self.provider} request failed; outcome may be unknown."
            ) from None
        try:
            data = json.loads(content)
        except (ValueError, RecursionError):
            raise ProviderUnavailable(
                f"{self.provider} returned invalid JSON."
            ) from None
        if not isinstance(data, dict):
            raise ProviderUnavailable(
                f"{self.provider} returned an invalid response."
            )
        credits = data.get("credits_used", data.get("credits"))
        credits_used = (
            credits
            if isinstance(credits, (int, float))
            and not isinstance(credits, bool)
            and credits >= 0
            else None
        )
        return data, credits_used

    def discover(self, query: str) -> list[SearchSource]:
        return self.discover_for_session(query, session_id="direct")

    def discover_for_session(
        self, query: str, *, session_id: str
    ) -> list[SearchSource]:
        if not query.strip() or len(query) > 300:
            raise ProviderUnavailable("The search query is invalid.")
        if self.provider == "tavily":
            payload: dict[str, object] = {
                "query": query,
                "search_depth": "basic",
                "max_results": MAX_RESULTS,
                "max_age_hours": -1,
                "include_answer": False,
                "include_raw_content": False,
                "auto_parameters": False,
            }
        else:
            payload = {
                "query": query,
                "type": "lite",
                "numResults": MAX_RESULTS,
            }
        operation_key = self._operation_key(
            session_id=session_id,
            stage="search",
            payload=payload,
        )

        def execute() -> tuple[list[SearchSource], float | int | None]:
            body, credits_used = self._post("/search", payload)
            results = body.get("results")
            if (
                not isinstance(results, list)
                or len(results) > MAX_RESULTS
                or body.get("answer") is not None
            ):
                raise ProviderUnavailable(
                    "Provider search results are invalid."
                )
            sources: list[SearchSource] = []
            seen: set[str] = set()
            for item in results:
                if not isinstance(item, dict):
                    raise ProviderUnavailable(
                        "Provider search result is invalid."
                    )
                url, title = item.get("url"), item.get("title")
                snippet = (
                    item.get("content", "")
                    if self.provider == "tavily"
                    else ""
                )
                if (
                    not isinstance(url, str)
                    or not _permitted_url(url)
                    or not isinstance(title, str)
                    or not title.strip()
                    or len(title) > MAX_TITLE_CHARS
                    or not isinstance(snippet, str)
                    or len(snippet) > MAX_SNIPPET_CHARS
                    or item.get("raw_content")
                    or item.get("text")
                    or item.get("summary")
                    or item.get("highlights")
                    or (self.provider == "exa" and item.get("content"))
                ):
                    raise ProviderUnavailable(
                        "Provider search result is invalid."
                    )
                if url in seen:
                    continue
                seen.add(url)
                sources.append(
                    SearchSource(
                        source_id=str(uuid4()),
                        title=title,
                        url=url,
                        provider=self.provider,
                        snippet=snippet,
                    )
                )
            return sources, credits_used

        return self._execute_operation(
            session_id=session_id,
            operation_key=operation_key,
            endpoint="/search",
            target_hosts=(),
            execute=execute,
        )

    def retrieve(self, source: SearchSource) -> RetrievedEvidence:
        return self.retrieve_for_session(source, session_id="direct")

    def retrieve_for_session(
        self, source: SearchSource, *, session_id: str
    ) -> RetrievedEvidence:
        if source.provider != self.provider or not _permitted_url(source.url):
            raise ProviderUnavailable("Source is outside the permitted scope.")
        if self.provider == "tavily":
            text = source.snippet
            if not text.strip():
                raise ProviderUnavailable(
                    "Source retrieval returned no evidence."
                )
            return RetrievedEvidence(
                source_id=source.source_id,
                title=source.title,
                url=source.url,
                provider=self.provider,
                retrieved_at=datetime.now(UTC).isoformat(),
                excerpt=text,
            )

        payload: dict[str, object] = {
            "urls": [source.url],
            "text": {"maxCharacters": MAX_EXCERPT_CHARS},
            "maxAgeHours": -1,
        }
        operation_key = self._operation_key(
            session_id=session_id,
            stage="contents",
            payload=payload,
        )

        def execute() -> tuple[RetrievedEvidence, float | int | None]:
            policy = validate_source_url(source.url, resolver=self._resolver)
            if not policy.allowed:
                raise ProviderUnavailable(
                    "Approved source URL failed safety checks "
                    f"({policy.reason})."
                )
            body, credits_used = self._post("/contents", payload)
            results = body.get("results")
            if not isinstance(results, list) or len(results) != 1:
                raise ProviderUnavailable(
                    "Source retrieval returned no evidence."
                )
            item = results[0]
            if not isinstance(item, dict) or item.get("url") != source.url:
                raise ProviderUnavailable(
                    "Source retrieval changed the approved URL."
                )
            text = item.get("text")
            if not isinstance(text, str) or not text.strip():
                raise ProviderUnavailable(
                    "Source retrieval returned no evidence."
                )
            if len(text) > MAX_EXCERPT_CHARS:
                raise ProviderUnavailable(
                    "Source evidence exceeded the size limit."
                )
            return (
                RetrievedEvidence(
                    source_id=source.source_id,
                    title=source.title,
                    url=source.url,
                    provider=self.provider,
                    retrieved_at=datetime.now(UTC).isoformat(),
                    excerpt=text,
                ),
                credits_used,
            )

        return self._execute_operation(
            session_id=session_id,
            operation_key=operation_key,
            endpoint="/contents",
            target_hosts=(urlsplit(source.url).hostname or "",),
            execute=execute,
        )

    def _operation_key(
        self, *, session_id: str, stage: str, payload: dict[str, object]
    ) -> str:
        canonical_payload = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        )
        value = "\n".join(
            (session_id, stage, self.provider, canonical_payload)
        )
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    def _record(
        self,
        *,
        session_id: str,
        operation_key: str,
        endpoint: str,
        target_hosts: tuple[str, ...],
        outcome: AuditOutcome,
        credits_used: float | int | None,
    ) -> None:
        event = ExternalCallAuditEvent(
            audit_id=str(uuid4()),
            timestamp_utc=datetime.now(UTC).isoformat(),
            session_id=session_id,
            operation_key=operation_key,
            provider=self.provider,
            endpoint=endpoint,
            target_hosts=target_hosts,
            mode="dry_run" if self._dry_run else "live",
            outcome=outcome,
            credits_used=credits_used,
        )
        self._audit_events.setdefault(session_id, []).append(event)

    def _execute_operation(
        self,
        *,
        session_id: str,
        operation_key: str,
        endpoint: str,
        target_hosts: tuple[str, ...],
        execute: Callable[[], tuple[T, float | int | None]],
    ) -> T:
        with self._session_lock(session_id):
            cache_key = (session_id, operation_key)
            with self._lock:
                if cache_key in self._successes:
                    self._record(
                        session_id=session_id,
                        operation_key=operation_key,
                        endpoint=endpoint,
                        target_hosts=target_hosts,
                        outcome="idempotent_replay",
                        credits_used=None,
                    )
                    return cast(T, self._successes[cache_key])
                if self._dry_run:
                    self._record(
                        session_id=session_id,
                        operation_key=operation_key,
                        endpoint=endpoint,
                        target_hosts=target_hosts,
                        outcome="dry_run",
                        credits_used=None,
                    )
                    raise ProviderUnavailable(
                        "Provider dry-run is enabled; no request was sent."
                    )
            try:
                response, credits_used = execute()
            except ProviderUnavailable:
                with self._lock:
                    self._record(
                        session_id=session_id,
                        operation_key=operation_key,
                        endpoint=endpoint,
                        target_hosts=target_hosts,
                        outcome="failed",
                        credits_used=None,
                    )
                raise
            with self._lock:
                self._successes[cache_key] = response
                self._record(
                    session_id=session_id,
                    operation_key=operation_key,
                    endpoint=endpoint,
                    target_hosts=target_hosts,
                    outcome="succeeded",
                    credits_used=credits_used,
                )
            return response

    @contextmanager
    def _session_lock(self, session_id: str) -> Iterator[None]:
        with self._lock:
            lock, users = self._session_locks.get(session_id, (RLock(), 0))
            self._session_locks[session_id] = (lock, users + 1)
        try:
            with lock:
                yield
        finally:
            with self._lock:
                _, users = self._session_locks[session_id]
                if users == 1:
                    del self._session_locks[session_id]
                else:
                    self._session_locks[session_id] = (lock, users - 1)

    def audit_events(self, session_id: str) -> list[dict[str, object]]:
        with self._lock:
            return [
                event.public()
                for event in self._audit_events.get(session_id, [])
            ]

    def clear_session(self, session_id: str) -> None:
        with self._session_lock(session_id):
            with self._lock:
                self._audit_events.pop(session_id, None)
                for key in [
                    key for key in self._successes if key[0] == session_id
                ]:
                    del self._successes[key]


def configured_company_research_service(
    *,
    environ: Mapping[str, str] | None = None,
    client: httpx.Client,
    resolver: object = socket,
    generation: GenerationPort | None = None,
) -> CompanyResearchService:
    """Build the locally configured provider workflow; live use is opt-in."""
    settings = os.environ if environ is None else environ
    enabled_value = settings.get("CAREERSIGNAL_LIVE_RESEARCH_ENABLED", "false")
    enabled = enabled_value.strip().casefold()
    if enabled not in {"true", "false"}:
        raise ValueError(
            "CAREERSIGNAL_LIVE_RESEARCH_ENABLED must be true or false."
        )
    live_enabled = enabled == "true"
    provider_value = (
        settings.get("CAREERSIGNAL_LIVE_RESEARCH_PROVIDER", "tavily")
        .strip()
        .casefold()
    )
    if provider_value not in ENDPOINTS:
        raise ValueError(
            "CAREERSIGNAL_LIVE_RESEARCH_PROVIDER must be tavily or exa."
        )
    provider = cast(ProviderName, provider_value)
    api_key = settings.get(
        "TAVILY_API_KEY" if provider == "tavily" else "EXA_API_KEY", ""
    ).strip()

    if live_enabled and not api_key:
        raise ValueError(
            f"The {provider} API key is required when live research "
            "is enabled."
        )

    adapter = CompanyResearchProvider(
        provider=provider,
        api_key=api_key,
        client=client,
        dry_run=not live_enabled,
        resolver=resolver,
    )
    return CompanyResearchService(
        search=adapter,
        retriever=adapter,
        generation=generation,
        provider_id=provider,
    )
