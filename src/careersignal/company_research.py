"""Bounded, in-memory company research workflows."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import threading
import time
from _thread import RLock
from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import wraps
from typing import (
    Concatenate,
    Literal,
    ParamSpec,
    Protocol,
    TypedDict,
    TypeVar,
    cast,
)
from uuid import UUID, uuid4

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, interrupt

logger = logging.getLogger("uvicorn.error")


class CompanyResearchError(Exception):
    """One safe, typed company research failure."""


class RunNotFound(CompanyResearchError):
    """The run is unknown or outside the active session scope."""


class ApprovalRejected(CompanyResearchError):
    """The approval does not bind to the exact current action."""


class ProviderUnavailable(CompanyResearchError):
    """An external provider cannot safely serve this request."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


@dataclass(frozen=True)
class SearchSource:
    """A discovered source waiting for user approval."""

    source_id: str
    title: str
    url: str
    provider: str
    snippet: str


@dataclass(frozen=True)
class RetrievedEvidence:
    """One approved source retrieved into short-lived run state."""

    source_id: str
    title: str
    url: str
    provider: str
    retrieved_at: str
    excerpt: str


@dataclass(frozen=True)
class DraftPreview:
    """A non-persistent cover-letter preview."""

    text: str
    provider: str
    model: str
    source_ids: tuple[str, ...]
    profile_fields: tuple[str, ...]


@dataclass(frozen=True)
class GeneratedAnswer:
    """Grounded answer with its gateway provider attribution."""

    text: str
    provider: str
    model: str


class SearchProviderPort(Protocol):
    """Discover permitted sources for an exact approved query."""

    def discover(self, query: str) -> list[SearchSource]:
        """Return bounded source candidates."""


class SourceRetrieverPort(Protocol):
    """Retrieve only an explicitly approved source."""

    def retrieve(self, source: SearchSource) -> RetrievedEvidence:
        """Return attributed evidence for one approved source."""


class GenerationPort(Protocol):
    """Generate grounded research answers and draft previews."""

    def answer(
        self,
        question: str,
        evidence: tuple[RetrievedEvidence, ...],
        *,
        cloud_approved: bool,
        history: tuple[dict[str, str], ...] = (),
        provider: Literal["cloud", "ollama"] = "cloud",
        model: str = "",
    ) -> GeneratedAnswer:
        """Return an answer grounded in retrieved evidence."""

    def draft(
        self,
        job_title: str,
        company: str,
        evidence: tuple[RetrievedEvidence, ...],
        profile: dict[str, object],
        *,
        instruction: str | None = None,
        current_text: str | None = None,
        provider: Literal["cloud", "ollama"] = "cloud",
        model: str = "",
    ) -> DraftPreview:
        """Return an in-session draft preview."""


class NoLiveSearchProvider:
    """Explicitly disabled search provider for offline-only builds."""

    def discover(self, query: str) -> list[SearchSource]:
        raise ProviderUnavailable(
            "No permitted live search provider is configured.",
            retryable=True,
        )


class NoLiveSourceRetriever:
    """Explicitly disabled retriever for offline-only builds."""

    def retrieve(self, source: SearchSource) -> RetrievedEvidence:
        raise ProviderUnavailable(
            "Source retrieval is unavailable until a live provider "
            "is configured."
        )


class NoLiveGeneration:
    """Model-free fallback for research and preview states."""

    def answer(
        self,
        question: str,
        evidence: tuple[RetrievedEvidence, ...],
        *,
        cloud_approved: bool,
        history: tuple[dict[str, str], ...] = (),
        provider: Literal["cloud", "ollama"] = "cloud",
        model: str = "",
    ) -> GeneratedAnswer:
        del question, cloud_approved, history, provider, model
        if not evidence:
            text = (
                "No approved source evidence is available. "
                "Provider or source access is not configured."
            )
        else:
            text = (
                "Evidence is available, but generation is not configured. "
                f"{len(evidence)} approved source(s) remain available."
            )
        return GeneratedAnswer(
            text=text,
            provider="not_configured",
            model="not_configured",
        )

    def draft(
        self,
        job_title: str,
        company: str,
        evidence: tuple[RetrievedEvidence, ...],
        profile: dict[str, object],
        *,
        instruction: str | None = None,
        current_text: str | None = None,
        provider: Literal["cloud", "ollama"] = "cloud",
        model: str = "",
    ) -> DraftPreview:
        raise ProviderUnavailable(
            "Cover-letter generation requires explicit model consent "
            "and a configured provider."
        )


class ResearchState(TypedDict, total=False):
    """LangGraph state held only in the active checkpointer."""

    run_id: str
    scope: str
    job_id: str
    job_title: str
    company: str
    query: str
    search_hash: str
    provider: str
    search_approval_version: int
    sources: list[dict[str, str]]
    approved_source_ids: tuple[str, ...]
    source_approval_version: int
    evidence: list[dict[str, str]]
    audit_events: list[dict[str, object]]
    conversation: list[dict[str, str]]
    question: str
    cloud_approved: bool
    generation_provider: Literal["cloud", "ollama"]
    generation_model: str
    draft_instruction: str
    draft_current_text: str
    draft: dict[str, object] | None
    draft_consent: bool
    status: str
    action: str
    error: str | None
    retryable: bool


def _discover_for_session(
    provider: SearchProviderPort, query: str, session_id: str
) -> list[SearchSource]:
    method = getattr(provider, "discover_for_session", None)
    if callable(method):
        session_method = cast(Callable[..., list[SearchSource]], method)
        return session_method(query, session_id=session_id)
    return provider.discover(query)


def _retrieve_for_session(
    provider: SourceRetrieverPort,
    source: SearchSource,
    session_id: str,
) -> RetrievedEvidence:
    method = getattr(provider, "retrieve_for_session", None)
    if callable(method):
        session_method = cast(Callable[..., RetrievedEvidence], method)
        return session_method(source, session_id=session_id)
    return provider.retrieve(source)


def _provider_audit_events(
    provider: object, session_id: str
) -> list[dict[str, object]]:
    method = getattr(provider, "audit_events", None)
    if not callable(method):
        return []
    reader = cast(Callable[[str], list[dict[str, object]]], method)
    return reader(session_id)


def _merge_audit_events(
    state: ResearchState, provider: object, session_id: str
) -> list[dict[str, object]]:
    events = list(state.get("audit_events", []))
    known_ids = {
        event.get("audit_id")
        for event in events
        if isinstance(event.get("audit_id"), str)
    }
    for event in _provider_audit_events(provider, session_id):
        audit_id = event.get("audit_id")
        if isinstance(audit_id, str) and audit_id not in known_ids:
            events.append(event)
            known_ids.add(audit_id)
    return events


def _clear_provider_session(provider: object, session_id: str) -> None:
    method = getattr(provider, "clear_session", None)
    if callable(method):
        clearer = cast(Callable[[str], None], method)
        clearer(session_id)


@dataclass(frozen=True)
class RunMetadata:
    """Non-sensitive run isolation and expiration metadata."""

    scope: str
    expires_at: float
    operations: int = 0


@dataclass(frozen=True)
class WorkflowObservation:
    """Sanitized company-research diagnostic event."""

    timestamp: str
    correlation_id: str
    run_id: str
    scope_hash: str
    stage: str
    outcome: str
    external_call: bool
    provider: str
    retryable: bool

    def public(self) -> dict[str, object]:
        return {
            "timestamp": self.timestamp,
            "correlation_id": self.correlation_id,
            "run_id": self.run_id,
            "scope_hash": self.scope_hash,
            "stage": self.stage,
            "outcome": self.outcome,
            "external_call": self.external_call,
            "provider": self.provider,
            "retryable": self.retryable,
        }


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _safe_source(source: SearchSource) -> dict[str, str]:
    return {
        "source_id": source.source_id,
        "title": source.title,
        "url": source.url,
        "provider": source.provider,
        "snippet": source.snippet,
    }


def _safe_evidence(evidence: RetrievedEvidence) -> dict[str, str]:
    return {
        "source_id": evidence.source_id,
        "title": evidence.title,
        "url": evidence.url,
        "provider": evidence.provider,
        "retrieved_at": evidence.retrieved_at,
        "excerpt": evidence.excerpt,
    }


P = ParamSpec("P")
R = TypeVar("R")


def _serialized(
    method: Callable[Concatenate[CompanyResearchService, P], R],
) -> Callable[Concatenate[CompanyResearchService, P], R]:
    @wraps(method)
    def guarded(
        self: CompanyResearchService, /, *args: P.args, **kwargs: P.kwargs
    ) -> R:
        run_id = kwargs.get("run_id")
        if not isinstance(run_id, UUID):
            raise TypeError("A run ID is required")
        with self._lock:
            lock, users = self._run_locks.get(run_id, (RLock(), 0))
            self._run_locks[run_id] = (lock, users + 1)
        try:
            with lock:
                return method(self, *args, **kwargs)
        finally:
            with self._lock:
                _, users = self._run_locks[run_id]
                if users == 1:
                    del self._run_locks[run_id]
                else:
                    self._run_locks[run_id] = (lock, users - 1)

    return guarded


class CompanyResearchService:
    """Own an isolated bounded set of LangGraph company research runs."""

    def __init__(
        self,
        *,
        search: SearchProviderPort | None = None,
        retriever: SourceRetrieverPort | None = None,
        generation: GenerationPort | None = None,
        provider_id: Literal["not_configured", "tavily", "exa"] = (
            "not_configured"
        ),
        ttl_seconds: float = 1_800,
        max_runs: int = 100,
    ) -> None:
        identities = (
            getattr(search, "provider", None),
            getattr(retriever, "provider", None),
        )
        if (
            provider_id == "not_configured"
            and any(identity in ("tavily", "exa") for identity in identities)
        ) or (
            provider_id != "not_configured"
            and any(identity != provider_id for identity in identities)
        ):
            raise ValueError("Research providers must match the approval.")
        self.search = search or NoLiveSearchProvider()
        self.retriever = retriever or NoLiveSourceRetriever()
        self.generation = generation or NoLiveGeneration()
        self.provider_id = provider_id
        self.ttl_seconds = ttl_seconds
        self.max_runs = max_runs
        self._lock = threading.Lock()
        self._run_locks: dict[UUID, tuple[RLock, int]] = {}
        self._generation_secret = secrets.token_bytes(32)
        self._generation_requests: dict[
            UUID, dict[UUID, tuple[bytes, dict[str, object] | None]]
        ] = {}
        self._runs: dict[UUID, RunMetadata] = {}
        self._observations: dict[UUID, list[WorkflowObservation]] = {}
        self._correlations: dict[UUID, str] = {}
        self._checkpointer = MemorySaver()
        self._graph = self._build_graph()

    def _observe(
        self,
        run_id: UUID,
        scope: str,
        *,
        stage: str,
        outcome: str,
        external_call: bool = False,
        provider: str = "not_configured",
        retryable: bool = False,
    ) -> None:
        correlation_id = self._correlations.setdefault(run_id, uuid4().hex)
        event = WorkflowObservation(
            timestamp=datetime.now(UTC).isoformat(),
            correlation_id=correlation_id,
            run_id=str(run_id),
            scope_hash=_digest(scope),
            stage=stage,
            outcome=outcome,
            external_call=external_call,
            provider=provider,
            retryable=retryable,
        )
        with self._lock:
            events = self._observations.setdefault(run_id, [])
            events.append(event)
            del events[:-100]
        logger.info(
            json.dumps(
                {
                    "event": "company_research",
                    **event.public(),
                },
                sort_keys=True,
            )
        )

    @_serialized
    def observations(
        self,
        *,
        scope: str,
        run_id: UUID,
    ) -> list[dict[str, object]]:
        state = self._authorize(scope, run_id)
        del state
        with self._lock:
            events = list(self._observations.get(run_id, ()))
        return [event.public() for event in events]

    def observation_snapshot(
        self, *, scope: str, run_id: UUID
    ) -> list[dict[str, object]]:
        """Read sanitized events without blocking an active run operation."""
        with self._lock:
            metadata = self._runs.get(run_id)
            if (
                metadata is None
                or metadata.scope != scope
                or metadata.expires_at <= time.monotonic()
            ):
                raise RunNotFound("The research run is unavailable.")
            return [
                event.public() for event in self._observations.get(run_id, ())
            ]

    def _config(self, run_id: UUID) -> RunnableConfig:
        return {"configurable": {"thread_id": str(run_id)}}

    def _provider_matches(self, provider: str) -> bool:
        if provider != self.provider_id:
            return False
        identities = (
            getattr(self.search, "provider", None),
            getattr(self.retriever, "provider", None),
        )
        if provider == "not_configured":
            return all(
                identity not in ("tavily", "exa") for identity in identities
            )
        return all(identity == provider for identity in identities)

    def _build_graph(
        self,
    ) -> CompiledStateGraph[ResearchState, None, ResearchState, ResearchState]:
        graph: StateGraph[
            ResearchState, None, ResearchState, ResearchState
        ] = StateGraph(ResearchState)

        def search_gate(state: ResearchState) -> ResearchState:
            query = state["query"]
            provider = state["provider"]
            if not query:
                query = f'"{state["company"]}" company research'
            search_hash = _digest(f"{provider}\n{query}")
            proposal = {
                "kind": "search",
                "provider": provider,
                "query": query,
                "search_hash": search_hash,
            }
            resume = interrupt(proposal)
            if (
                not isinstance(resume, dict)
                or resume.get("approved") is not True
            ):
                return {
                    **state,
                    "status": "cancelled",
                    "error": "Search approval was cancelled.",
                }
            if (
                resume.get("search_hash") != search_hash
                or resume.get("search_approval_version")
                != state["search_approval_version"]
            ):
                return {
                    **state,
                    "status": "failed",
                    "error": "Search approval no longer matches the proposal.",
                }
            return {
                **state,
                "query": query,
                "search_hash": search_hash,
                "status": "discovering",
            }

        def discover(state: ResearchState) -> ResearchState:
            if state["status"] == "discovering":
                if not self._provider_matches(state["provider"]):
                    return {
                        **state,
                        "status": "failed",
                        "error": "Provider no longer matches the approval.",
                        "retryable": False,
                    }
                try:
                    sources = _discover_for_session(
                        self.search, state["query"], state["run_id"]
                    )
                except CompanyResearchError as error:
                    return {
                        **state,
                        "audit_events": _merge_audit_events(
                            state, self.search, state["run_id"]
                        ),
                        "status": "failed",
                        "error": str(error),
                        "retryable": (
                            isinstance(error, ProviderUnavailable)
                            and error.retryable
                        ),
                    }
                source_ids = [source.source_id for source in sources]
                if not sources:
                    return {
                        **state,
                        "audit_events": _merge_audit_events(
                            state, self.search, state["run_id"]
                        ),
                        "status": "failed",
                        "error": (
                            "No sources were found. Try a different query."
                        ),
                        "retryable": False,
                    }
                if (
                    len(source_ids) != len(set(source_ids))
                    or any(not source_id for source_id in source_ids)
                    or (
                        state["provider"] != "not_configured"
                        and any(
                            source.provider != state["provider"]
                            for source in sources
                        )
                    )
                ):
                    return {
                        **state,
                        "audit_events": _merge_audit_events(
                            state, self.search, state["run_id"]
                        ),
                        "status": "failed",
                        "error": "Search returned invalid source identities.",
                        "retryable": False,
                    }
                return {
                    **state,
                    "audit_events": _merge_audit_events(
                        state, self.search, state["run_id"]
                    ),
                    "sources": [
                        _safe_source(source) for source in sources[:20]
                    ],
                    "source_approval_version": state["source_approval_version"]
                    + 1,
                    "status": "awaiting_source_approval",
                    "retryable": False,
                }
            return state

        def source_gate(state: ResearchState) -> ResearchState:
            if state["status"] != "awaiting_source_approval":
                return state
            proposal = {
                "kind": "sources",
                "sources": state["sources"],
                "source_approval_version": state["source_approval_version"],
            }
            resume = interrupt(proposal)
            if (
                not isinstance(resume, dict)
                or resume.get("approved") is not True
            ):
                return {
                    **state,
                    "status": "cancelled",
                    "error": "Source approval was cancelled.",
                }
            ids = resume.get("source_ids")
            if (
                resume.get("source_approval_version")
                != state["source_approval_version"]
                or not isinstance(ids, list)
                or not all(isinstance(source_id, str) for source_id in ids)
            ):
                return {
                    **state,
                    "status": "failed",
                    "error": "Source approval no longer matches the proposal.",
                }
            allowed = {source["source_id"] for source in state["sources"]}
            if any(source_id not in allowed for source_id in ids):
                return {
                    **state,
                    "status": "failed",
                    "error": "One or more sources were not discovered.",
                }
            return {
                **state,
                "approved_source_ids": tuple(dict.fromkeys(ids)),
                "status": "retrieving",
            }

        def retrieve(state: ResearchState) -> ResearchState:
            if state["status"] != "retrieving":
                return state
            if not self._provider_matches(state["provider"]):
                return {
                    **state,
                    "status": "failed",
                    "error": "Provider no longer matches the approval.",
                    "retryable": False,
                }
            evidence: list[dict[str, str]] = []
            failures = 0
            retryable = True
            allowed = {
                source["source_id"]: source for source in state["sources"]
            }
            for source_id in state["approved_source_ids"]:
                source_data = allowed[source_id]
                source = SearchSource(
                    source_id=source_data["source_id"],
                    title=source_data["title"],
                    url=source_data["url"],
                    provider=source_data["provider"],
                    snippet=source_data["snippet"],
                )
                try:
                    item = _retrieve_for_session(
                        self.retriever, source, state["run_id"]
                    )
                except CompanyResearchError as error:
                    failures += 1
                    retryable = retryable and (
                        isinstance(error, ProviderUnavailable)
                        and error.retryable
                    )
                    continue
                if (
                    item.source_id != source.source_id
                    or item.url != source.url
                    or item.provider != source.provider
                ):
                    failures += 1
                    retryable = False
                    continue
                evidence.append(_safe_evidence(item))
            return {
                **state,
                "audit_events": _merge_audit_events(
                    state, self.retriever, state["run_id"]
                ),
                "evidence": evidence,
                "status": "ready" if evidence else "failed",
                "error": (
                    "Some approved sources could not be retrieved."
                    if evidence and failures
                    else None
                    if evidence
                    else "No approved source evidence could be retrieved."
                ),
                "retryable": not evidence and failures > 0 and retryable,
            }

        def chat(state: ResearchState) -> ResearchState:
            evidence = tuple(
                RetrievedEvidence(
                    source_id=item["source_id"],
                    title=item["title"],
                    url=item["url"],
                    provider=item["provider"],
                    retrieved_at=item["retrieved_at"],
                    excerpt=item["excerpt"],
                )
                for item in state["evidence"]
            )
            question = state.get("question", "")
            generated = self.generation.answer(
                question,
                evidence,
                cloud_approved=state.get("cloud_approved", False),
                history=tuple(state["conversation"][-5:]),
                provider=state.get("generation_provider", "cloud"),
                model=state.get("generation_model", ""),
            )
            if len(generated.text) > 8_000:
                raise ProviderUnavailable("The generated answer is too long.")
            conversation = list(state["conversation"])
            conversation.append(
                {
                    "question": question,
                    "answer": generated.text,
                    "provider": generated.provider,
                    "model": generated.model,
                }
            )
            return {**state, "conversation": conversation, "status": "ready"}

        def draft_gate(state: ResearchState) -> ResearchState:
            evidence_ids = tuple(
                item["source_id"] for item in state["evidence"]
            )
            proposal = {
                "kind": "draft",
                "provider": state.get("generation_provider", "cloud"),
                "model": state.get("generation_model", ""),
                "source_ids": evidence_ids,
                "profile_fields": state.get("draft_profile_fields", []),
            }
            resume = interrupt(proposal)
            if (
                not isinstance(resume, dict)
                or resume.get("approved") is not True
            ):
                return {
                    **state,
                    "status": "ready",
                    "error": "Draft generation was not approved.",
                }
            profile = resume.get("profile")
            if not isinstance(profile, dict):
                return {
                    **state,
                    "status": "ready",
                    "error": "Reviewed profile evidence was not provided.",
                }
            evidence = tuple(
                RetrievedEvidence(
                    source_id=item["source_id"],
                    title=item["title"],
                    url=item["url"],
                    provider=item["provider"],
                    retrieved_at=item["retrieved_at"],
                    excerpt=item["excerpt"],
                )
                for item in state["evidence"]
            )
            try:
                draft = self.generation.draft(
                    state["job_title"],
                    state["company"],
                    evidence,
                    profile,
                    instruction=state.get("draft_instruction") or None,
                    current_text=state.get("draft_current_text") or None,
                    provider=state.get("generation_provider", "cloud"),
                    model=state.get("generation_model", ""),
                )
            except CompanyResearchError as error:
                return {
                    **state,
                    "status": "ready",
                    "error": str(error),
                }
            return {
                **state,
                "draft": {
                    "text": draft.text,
                    "provider": draft.provider,
                    "model": draft.model,
                    "source_ids": list(draft.source_ids),
                    "profile_fields": list(draft.profile_fields),
                },
                "draft_consent": True,
                "status": "ready",
                "error": None,
            }

        def entry(
            state: ResearchState,
        ) -> Literal[
            "search_gate",
            "chat",
            "draft_gate",
            "discover",
            "retrieve",
        ]:
            action = state.get("action", "create")
            if action == "chat":
                return "chat"
            if action == "draft":
                return "draft_gate"
            if action == "retry":
                if state.get("approved_source_ids"):
                    return "retrieve"
                return "discover"
            return "search_gate"

        graph.add_node("search_gate", search_gate)
        graph.add_node("discover", discover)
        graph.add_node("source_gate", source_gate)
        graph.add_node("retrieve", retrieve)
        graph.add_node("chat", chat)
        graph.add_node("draft_gate", draft_gate)
        graph.add_conditional_edges(START, entry)
        graph.add_edge("search_gate", "discover")
        graph.add_edge("discover", "source_gate")
        graph.add_edge("source_gate", "retrieve")
        graph.add_edge("retrieve", END)
        graph.add_edge("chat", END)
        graph.add_edge("draft_gate", END)
        return graph.compile(checkpointer=self._checkpointer)

    def _clean_expired(self, now: float) -> None:
        expired = [
            run_id
            for run_id, metadata in self._runs.items()
            if metadata.expires_at <= now and run_id not in self._run_locks
        ]
        for run_id in expired:
            del self._runs[run_id]
            self._observations.pop(run_id, None)
            self._correlations.pop(run_id, None)
            self._checkpointer.delete_thread(str(run_id))
            self._clear_run_provider_state(run_id)

    def _clear_run_provider_state(self, run_id: UUID) -> None:
        self._generation_requests.pop(run_id, None)
        session_id = str(run_id)
        _clear_provider_session(self.search, session_id)
        _clear_provider_session(self.retriever, session_id)

    def _authorize(self, scope: str, run_id: UUID) -> ResearchState:
        now = time.monotonic()
        with self._lock:
            self._clean_expired(now)
            metadata = self._runs.get(run_id)
            if metadata is not None and metadata.expires_at <= now:
                del self._runs[run_id]
                self._observations.pop(run_id, None)
                self._correlations.pop(run_id, None)
                self._checkpointer.delete_thread(str(run_id))
                self._clear_run_provider_state(run_id)
                metadata = None
            if metadata is None or metadata.scope != scope:
                raise RunNotFound("The research run is unavailable.")
            metadata = RunMetadata(
                scope=scope,
                expires_at=now + self.ttl_seconds,
                operations=metadata.operations,
            )
            self._runs[run_id] = metadata
        state = self._graph.get_state(self._config(run_id)).values
        if not isinstance(state, dict):
            raise RunNotFound("The research run is unavailable.")
        return cast(ResearchState, state)

    def _claim_operation(self, scope: str, run_id: UUID) -> None:
        with self._lock:
            metadata = self._runs.get(run_id)
            if metadata is None or metadata.scope != scope:
                raise RunNotFound("The research run is unavailable.")
            if metadata.operations >= 40:
                raise CompanyResearchError(
                    "This research run reached its operation limit; "
                    "start a new run."
                )
            self._runs[run_id] = RunMetadata(
                scope=scope,
                expires_at=metadata.expires_at,
                operations=metadata.operations + 1,
            )

    @_serialized
    def generate_once(
        self,
        *,
        scope: str,
        run_id: UUID,
        key: UUID,
        payload: dict[str, object],
        operation: Callable[[], dict[str, object]],
    ) -> dict[str, object]:
        """Replay a generation result without retaining raw request data."""
        self._authorize(scope, run_id)
        fingerprint = hmac.digest(
            self._generation_secret,
            json.dumps(
                payload,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=True,
            ).encode(),
            "sha256",
        )
        requests = self._generation_requests.setdefault(run_id, {})
        previous = requests.get(key)
        if previous is not None:
            if not hmac.compare_digest(previous[0], fingerprint):
                raise ApprovalRejected(
                    "Idempotency key was used for a different request."
                )
            if previous[1] is None:
                raise ApprovalRejected(
                    "The previous generation outcome is uncertain; "
                    "start a new run."
                )
            return deepcopy(previous[1])
        if len(requests) >= 40:
            raise CompanyResearchError(
                "Generation limit reached; start a new run."
            )
        requests[key] = (fingerprint, None)
        result = operation()
        requests[key] = (fingerprint, deepcopy(result))
        return result

    def create(
        self,
        *,
        scope: str,
        job_id: UUID,
        job_title: str,
        company: str,
        query: str | None = None,
    ) -> dict[str, object]:
        now = time.monotonic()
        with self._lock:
            self._clean_expired(now)
            if len(self._runs) >= self.max_runs:
                raise CompanyResearchError(
                    "Too many active research sessions; "
                    "clear one and try again."
                )
            run_id = uuid4()
            self._runs[run_id] = RunMetadata(
                scope=scope,
                expires_at=now + self.ttl_seconds,
            )
            self._observations[run_id] = []
            self._correlations[run_id] = uuid4().hex
        self._observe(
            run_id,
            scope,
            stage="initialize",
            outcome="awaiting_search_approval",
        )
        proposed_query = query or f'"{company}" company research'
        initial: ResearchState = {
            "run_id": str(run_id),
            "scope": scope,
            "job_id": str(job_id),
            "job_title": job_title,
            "company": company,
            "query": proposed_query,
            "provider": self.provider_id,
            "search_hash": _digest(f"{self.provider_id}\n{proposed_query}"),
            "search_approval_version": 1,
            "sources": [],
            "approved_source_ids": (),
            "source_approval_version": 1,
            "evidence": [],
            "audit_events": [],
            "conversation": [],
            "question": "",
            "draft": None,
            "draft_consent": False,
            "status": "awaiting_search_approval",
            "action": "create",
            "error": None,
            "retryable": False,
        }
        result = self._graph.invoke(initial, self._config(run_id))
        return self.public_state(run_id, scope, result)

    @_serialized
    def approve_search(
        self,
        *,
        scope: str,
        run_id: UUID,
        search_hash: str,
        search_approval_version: int,
    ) -> dict[str, object]:
        state = self._authorize(scope, run_id)
        self._claim_operation(scope, run_id)
        if (
            state["status"] != "awaiting_search_approval"
            or state["search_hash"] != search_hash
            or state["search_approval_version"] != search_approval_version
        ):
            raise ApprovalRejected(
                "The search approval no longer matches this run."
            )
        self._observe(run_id, scope, stage="search", outcome="started")
        try:
            result = self._graph.invoke(
                Command(
                    resume={
                        "approved": True,
                        "search_hash": search_hash,
                        "search_approval_version": search_approval_version,
                    }
                ),
                self._config(run_id),
            )
        except Exception:
            self._observe(run_id, scope, stage="search", outcome="failed")
            raise
        self._observe(
            run_id,
            scope,
            stage="search",
            outcome=str(result.get("status", "unknown")),
            external_call=(
                str(result.get("status")) == "awaiting_source_approval"
            ),
            provider=str(result.get("provider", "not_configured")),
        )
        return self.public_state(run_id, scope, result)

    @_serialized
    def approve_sources(
        self,
        *,
        scope: str,
        run_id: UUID,
        source_ids: list[str],
        source_approval_version: int,
    ) -> dict[str, object]:
        state = self._authorize(scope, run_id)
        self._claim_operation(scope, run_id)
        if (
            state["status"] != "awaiting_source_approval"
            or state["source_approval_version"] != source_approval_version
        ):
            raise ApprovalRejected(
                "The source approval no longer matches this run."
            )
        allowed = {source["source_id"] for source in state["sources"]}
        if (
            not source_ids
            or len(source_ids) != len(set(source_ids))
            or any(source_id not in allowed for source_id in source_ids)
        ):
            raise ApprovalRejected(
                "Select distinct sources discovered for this run."
            )
        self._observe(run_id, scope, stage="retrieve", outcome="started")
        try:
            result = self._graph.invoke(
                Command(
                    resume={
                        "approved": True,
                        "source_ids": list(dict.fromkeys(source_ids)),
                        "source_approval_version": source_approval_version,
                    }
                ),
                self._config(run_id),
            )
        except Exception:
            self._observe(run_id, scope, stage="retrieve", outcome="failed")
            raise
        self._observe(
            run_id,
            scope,
            stage="retrieve",
            outcome=str(result.get("status", "unknown")),
            external_call=True,
            provider=str(result.get("provider", "not_configured")),
        )
        return self.public_state(run_id, scope, result)

    @_serialized
    def retry(
        self,
        *,
        scope: str,
        run_id: UUID,
    ) -> dict[str, object]:
        state = self._authorize(scope, run_id)
        self._claim_operation(scope, run_id)
        if state["status"] != "failed" or not state.get("retryable", False):
            raise CompanyResearchError(
                "The run is not in a retryable failed state."
            )
        if state["approved_source_ids"]:
            retry_state: ResearchState = {
                **state,
                "action": "retry",
                "status": "retrieving",
                "error": None,
            }
        else:
            if not state["search_hash"] or not state["query"]:
                raise CompanyResearchError(
                    "Search approval is missing; reapprove the exact query."
                )
            retry_state = {
                **state,
                "action": "retry",
                "status": "discovering",
                "error": None,
            }
        result = self._graph.invoke(retry_state, self._config(run_id))
        self._observe(
            run_id,
            scope,
            stage="retry",
            outcome=str(result.get("status", "unknown")),
            external_call=True,
            provider=str(result.get("provider", "not_configured")),
            retryable=True,
        )
        return self.public_state(run_id, scope, result)

    @_serialized
    def chat(
        self,
        *,
        scope: str,
        run_id: UUID,
        question: str,
        provider_approved: bool,
        provider: Literal["cloud", "ollama"] = "cloud",
        model: str = "",
    ) -> dict[str, object]:
        if not provider_approved:
            raise ApprovalRejected(
                "Generation requires per-question approval."
            )
        if provider not in ("cloud", "ollama") or (
            provider == "ollama" and not model.strip()
        ):
            raise ApprovalRejected("A valid generation provider is required.")
        state = self._authorize(scope, run_id)
        if len(state["conversation"]) >= 20:
            raise CompanyResearchError(
                "Conversation limit reached; start a new run."
            )
        self._claim_operation(scope, run_id)
        if state["status"] != "ready":
            raise CompanyResearchError(
                "Approved evidence is not ready for a follow-up."
            )
        chat_state: ResearchState = {
            **state,
            "action": "chat",
            "question": question,
            "cloud_approved": provider_approved,
            "generation_provider": provider,
            "generation_model": model,
        }
        self._observe(run_id, scope, stage="answer", outcome="started")
        try:
            result = self._graph.invoke(chat_state, self._config(run_id))
        except Exception:
            self._observe(run_id, scope, stage="answer", outcome="failed")
            raise
        self._observe(run_id, scope, stage="answer", outcome="completed")
        return self.public_state(run_id, scope, result)

    @_serialized
    def approve_draft(
        self,
        *,
        scope: str,
        run_id: UUID,
        profile: dict[str, object],
        provider_approved: bool,
        source_ids: list[str],
        instruction: str | None = None,
        current_text: str | None = None,
        provider: Literal["cloud", "ollama"] = "cloud",
        model: str = "",
    ) -> dict[str, object]:
        state = self._authorize(scope, run_id)
        self._claim_operation(scope, run_id)
        if state["status"] != "ready":
            raise CompanyResearchError(
                "Evidence is not ready for cover-letter generation."
            )
        evidence_ids = [item["source_id"] for item in state["evidence"]]
        if not provider_approved or set(source_ids) != set(evidence_ids):
            raise ApprovalRejected(
                "The draft approval must include the provider "
                "and exact evidence."
            )
        if provider not in ("cloud", "ollama") or (
            provider == "ollama" and not model.strip()
        ):
            raise ApprovalRejected("A valid generation provider is required.")
        draft_state: ResearchState = {
            **state,
            "action": "draft",
            "draft_instruction": instruction or "",
            "draft_current_text": current_text or "",
            "generation_provider": provider,
            "generation_model": model,
        }
        current_draft_text = current_text.strip() if current_text else ""
        if instruction or current_text:
            if not instruction or not instruction.strip():
                raise ApprovalRejected("A draft edit instruction is required.")
            if not current_text or not current_text.strip():
                raise ApprovalRejected("The latest draft text is required.")
            existing_draft = state.get("draft")
            if isinstance(existing_draft, dict):
                draft_state["draft"] = {
                    **existing_draft,
                    "text": current_draft_text,
                }
        result = self._graph.invoke(draft_state, self._config(run_id))
        interrupt_state = result
        if "__interrupt__" not in interrupt_state:
            return self.public_state(run_id, scope, result)
        resume_result = self._graph.invoke(
            Command(resume={"approved": True, "profile": profile}),
            self._config(run_id),
        )
        if instruction or current_text:
            if resume_result.get("error"):
                rollback_draft = draft_state.get("draft")
                if isinstance(rollback_draft, dict):
                    self._graph.update_state(
                        self._config(run_id),
                        {"draft": rollback_draft, "error": None},
                    )
                raise ProviderUnavailable(
                    str(resume_result["error"]),
                    retryable=True,
                )
            revised_draft = resume_result.get("draft")
            revised_text = (
                revised_draft.get("text")
                if isinstance(revised_draft, dict)
                else None
            )
            if isinstance(revised_text, str):
                original = " ".join(current_draft_text.split())
                revised = " ".join(revised_text.split())
                unchanged = revised == original
                if unchanged:
                    rollback_draft = draft_state.get("draft")
                    if isinstance(rollback_draft, dict):
                        self._graph.update_state(
                            self._config(run_id),
                            {"draft": rollback_draft, "error": None},
                        )
                    raise ProviderUnavailable(
                        "The model returned an unchanged draft.",
                        retryable=True,
                    )
        return self.public_state(run_id, scope, resume_result)

    @_serialized
    def cancel(self, *, scope: str, run_id: UUID) -> dict[str, object]:
        self._authorize(scope, run_id)
        with self._lock:
            self._runs.pop(run_id, None)
            self._observations.pop(run_id, None)
            self._correlations.pop(run_id, None)
        self._checkpointer.delete_thread(str(run_id))
        self._clear_run_provider_state(run_id)
        public: dict[str, object] = {
            "status": "cancelled",
            "error": "The research run was cancelled.",
        }
        return self.public_state(run_id, scope, public)

    @_serialized
    def clear(self, *, scope: str, run_id: UUID) -> None:
        state = self._authorize(scope, run_id)
        del state
        with self._lock:
            self._runs.pop(run_id, None)
            self._observations.pop(run_id, None)
            self._correlations.pop(run_id, None)
        self._checkpointer.delete_thread(str(run_id))
        self._clear_run_provider_state(run_id)

    def clear_scope(self, scope: str) -> None:
        """Clear every active checkpoint owned by a browser session."""
        with self._lock:
            run_ids = [
                run_id
                for run_id, metadata in self._runs.items()
                if metadata.scope == scope
            ]
        for run_id in run_ids:
            try:
                self.clear(scope=scope, run_id=run_id)
            except RunNotFound:
                pass

    def public_state(
        self,
        run_id: UUID,
        scope: str,
        result: Mapping[str, object],
    ) -> dict[str, object]:
        metadata = result.get("__interrupt__")
        if isinstance(metadata, list) and metadata:
            interrupt_value = getattr(metadata[0], "value", None)
            if isinstance(interrupt_value, dict):
                if interrupt_value["kind"] == "search":
                    return {
                        "run_id": str(run_id),
                        "status": "awaiting_search_approval",
                        "provider": interrupt_value["provider"],
                        "query": interrupt_value["query"],
                        "search_hash": interrupt_value["search_hash"],
                        "search_approval_version": 1,
                        "sources": [],
                        "evidence": [],
                        "audit_events": result.get("audit_events", []),
                        "conversation": [],
                        "draft": None,
                        "error": None,
                    }
                if interrupt_value["kind"] == "sources":
                    return {
                        "run_id": str(run_id),
                        "status": "awaiting_source_approval",
                        "provider": result.get("provider", "not_configured"),
                        "query": result.get("query"),
                        "search_hash": result.get("search_hash"),
                        "search_approval_version": result.get(
                            "search_approval_version"
                        ),
                        "source_approval_version": interrupt_value[
                            "source_approval_version"
                        ],
                        "sources": interrupt_value["sources"],
                        "evidence": [],
                        "audit_events": result.get("audit_events", []),
                        "conversation": [],
                        "draft": None,
                        "error": None,
                    }
                if interrupt_value["kind"] == "draft":
                    return {
                        "run_id": str(run_id),
                        "status": "awaiting_draft_approval",
                        "provider": "existing_generation_gateway",
                        "source_ids": interrupt_value["source_ids"],
                        "profile_fields": interrupt_value["profile_fields"],
                        "sources": result.get("sources", []),
                        "evidence": result.get("evidence", []),
                        "audit_events": result.get("audit_events", []),
                        "conversation": result.get("conversation", []),
                        "draft": result.get("draft"),
                        "error": None,
                    }

        approved_source_ids = result.get("approved_source_ids", ())
        if not isinstance(approved_source_ids, (tuple, list)):
            raise CompanyResearchError("Invalid research run state.")
        return {
            "run_id": str(run_id),
            "status": result.get("status", "unknown"),
            "provider": result.get("provider", "not_configured"),
            "query": result.get("query"),
            "search_hash": result.get("search_hash"),
            "search_approval_version": result.get("search_approval_version"),
            "source_approval_version": result.get("source_approval_version"),
            "sources": result.get("sources", []),
            "approved_source_ids": list(approved_source_ids),
            "evidence": result.get("evidence", []),
            "audit_events": result.get("audit_events", []),
            "conversation": result.get("conversation", []),
            "draft": result.get("draft"),
            "error": result.get("error"),
            "retryable": bool(result.get("retryable", False)),
        }
