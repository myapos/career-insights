"""Offline tests for bounded company research workflow state."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from typing import Literal
from uuid import UUID, uuid4

import pytest

from careersignal.company_research import (
    ApprovalRejected,
    CompanyResearchError,
    CompanyResearchService,
    DraftPreview,
    GeneratedAnswer,
    ProviderUnavailable,
    RetrievedEvidence,
    RunNotFound,
    SearchSource,
)
from careersignal.company_research_evaluation import (
    GroundingCase,
    evaluate_grounding,
    evaluate_grounding_cases,
)
from careersignal.company_research_retrieval import validate_source_url


class FakeSearch:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def discover(self, query: str) -> list[SearchSource]:
        self.queries.append(query)
        return [
            SearchSource(
                source_id="source-1",
                title="Fictional company page",
                url="https://example.test/company",
                provider="fictional",
                snippet="A fictional permitted overview.",
            )
        ]


class FakeRetriever:
    def __init__(self) -> None:
        self.source_ids: list[str] = []

    def retrieve(self, source: SearchSource) -> RetrievedEvidence:
        self.source_ids.append(source.source_id)
        return RetrievedEvidence(
            source_id=source.source_id,
            title=source.title,
            url=source.url,
            provider=source.provider,
            retrieved_at="2026-12-26",
            excerpt="The fictional company builds reporting tools.",
        )


class FakeGeneration:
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
        assert cloud_approved
        return GeneratedAnswer(
            text=f"Grounded: {question} ({len(evidence)} sources)",
            provider="fictional",
            model="fixture",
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
        text = f"Dear {company}, I am interested in {job_title}."
        if instruction and "fail" in instruction.casefold():
            raise ProviderUnavailable("Draft edit unavailable.")
        if instruction and "short" in instruction.casefold() and current_text:
            text = f"Dear {company}. Short form."
        if (
            instruction
            and "unchanged" in instruction.casefold()
            and current_text
        ):
            text = current_text
        return DraftPreview(
            text=text,
            provider="fictional",
            model="fixture",
            source_ids=tuple(item.source_id for item in evidence),
            profile_fields=tuple(str(field) for field in profile),
        )


class FailOnceSearch(FakeSearch):
    def __init__(self) -> None:
        super().__init__()
        self.failed = False

    def discover(self, query: str) -> list[SearchSource]:
        if not self.failed:
            self.failed = True
            raise ProviderUnavailable(
                "simulated discovery failure", retryable=True
            )
        return super().discover(query)


def test_search_and_source_approvals_resume_once() -> None:
    search = FakeSearch()
    retriever = FakeRetriever()
    service = CompanyResearchService(
        search=search,
        retriever=retriever,
        generation=FakeGeneration(),
    )
    run = service.create(
        scope="browser-1",
        job_id=uuid4(),
        job_title="Python Engineer",
        company="Fictional Labs",
    )
    assert run["status"] == "awaiting_search_approval"

    approved = service.approve_search(
        scope="browser-1",
        run_id=UUID(str(run["run_id"])),
        search_hash=str(run["search_hash"]),
        search_approval_version=1,
    )
    assert approved["status"] == "awaiting_source_approval"
    sources = approved["sources"]
    assert isinstance(sources, list)
    assert sources[0]["source_id"] == "source-1"
    assert search.queries == ['"Fictional Labs" company research']

    retrieved = service.approve_sources(
        scope="browser-1",
        run_id=UUID(str(run["run_id"])),
        source_ids=["source-1"],
        source_approval_version=2,
    )
    assert retrieved["status"] == "ready"
    evidence = retrieved["evidence"]
    assert isinstance(evidence, list)
    assert evidence[0]["source_id"] == "source-1"
    assert retriever.source_ids == ["source-1"]


def test_stale_search_approval_is_rejected() -> None:
    service = CompanyResearchService()
    run = service.create(
        scope="browser-1",
        job_id=uuid4(),
        job_title="Engineer",
        company="Fictional Labs",
    )
    with pytest.raises(ApprovalRejected):
        service.approve_search(
            scope="browser-1",
            run_id=UUID(str(run["run_id"])),
            search_hash="changed",
            search_approval_version=1,
        )


def test_run_is_isolated_by_scope_and_cancel_clears_it() -> None:
    service = CompanyResearchService()
    run = service.create(
        scope="browser-1",
        job_id=uuid4(),
        job_title="Engineer",
        company="Fictional Labs",
    )
    run_id = UUID(str(run["run_id"]))

    with pytest.raises(RunNotFound):
        service.cancel(scope="browser-2", run_id=run_id)

    cancelled = service.cancel(scope="browser-1", run_id=run_id)
    assert cancelled["status"] == "cancelled"
    assert not service._graph.get_state(service._config(run_id)).values
    with pytest.raises(RunNotFound):
        service.cancel(scope="browser-1", run_id=run_id)


def test_retry_reuses_search_approval_without_repeating_it() -> None:
    search = FailOnceSearch()
    service = CompanyResearchService(
        search=search,
        retriever=FakeRetriever(),
        generation=FakeGeneration(),
    )
    run = service.create(
        scope="browser-1",
        job_id=uuid4(),
        job_title="Python Engineer",
        company="Fictional Labs",
    )
    run_id = UUID(str(run["run_id"]))
    failed = service.approve_search(
        scope="browser-1",
        run_id=run_id,
        search_hash=str(run["search_hash"]),
        search_approval_version=1,
    )
    assert failed["status"] == "failed"

    retried = service.retry(scope="browser-1", run_id=run_id)
    assert retried["status"] == "awaiting_source_approval"
    sources = retried["sources"]
    assert isinstance(sources, list)
    assert sources[0]["source_id"] == "source-1"
    assert search.queries == ['"Fictional Labs" company research']


def test_chat_and_draft_require_approved_evidence_and_consent() -> None:
    service = CompanyResearchService(
        search=FakeSearch(),
        retriever=FakeRetriever(),
        generation=FakeGeneration(),
    )
    run = service.create(
        scope="browser-1",
        job_id=uuid4(),
        job_title="Python Engineer",
        company="Fictional Labs",
    )
    run_id = UUID(str(run["run_id"]))
    approved = service.approve_search(
        scope="browser-1",
        run_id=run_id,
        search_hash=str(run["search_hash"]),
        search_approval_version=1,
    )
    source_approval_version = approved["source_approval_version"]
    assert isinstance(source_approval_version, int)
    service.approve_sources(
        scope="browser-1",
        run_id=run_id,
        source_ids=["source-1"],
        source_approval_version=source_approval_version,
    )

    with pytest.raises(ApprovalRejected, match="per-question approval"):
        service.chat(
            scope="browser-1",
            run_id=run_id,
            question="What does the company build?",
            provider_approved=False,
        )
    chatted = service.chat(
        scope="browser-1",
        run_id=run_id,
        question="What does the company build?",
        provider_approved=True,
    )
    assert chatted["status"] == "ready"
    conversation = chatted["conversation"]
    assert isinstance(conversation, list)
    assert conversation[0]["answer"].startswith("Grounded:")
    assert conversation[0]["provider"] == "fictional"

    draft = service.approve_draft(
        scope="browser-1",
        run_id=run_id,
        provider_approved=True,
        source_ids=["source-1"],
        profile={"skills": ["Python"], "experience": "Reporting tools"},
    )
    assert draft["status"] == "ready"
    preview = draft["draft"]
    assert isinstance(preview, dict)
    assert preview["provider"] == "fictional"
    assert preview["profile_fields"] == ["skills", "experience"]

    edited = service.approve_draft(
        scope="browser-1",
        run_id=run_id,
        provider_approved=True,
        source_ids=["source-1"],
        profile={"skills": ["Python"], "experience": "Reporting tools"},
        instruction="Make it shorter.",
        current_text=(
            "Dear Fictional Labs, I am interested in Python Engineer."
        ),
    )
    edited_preview = edited["draft"]
    assert isinstance(edited_preview, dict)
    assert edited_preview["text"] == ("Dear Fictional Labs. Short form.")
    edited_text = str(edited_preview["text"])
    current_text = "Dear Fictional Labs, I am interested in Python Engineer."
    assert len(edited_text) < len(current_text)

    after_edit = service.chat(
        scope="browser-1",
        run_id=run_id,
        question="Did the draft change?",
        provider_approved=True,
    )
    persisted_draft = after_edit["draft"]
    assert isinstance(persisted_draft, dict)
    assert persisted_draft["text"] == edited_text

    with pytest.raises(ProviderUnavailable, match="Draft edit unavailable"):
        service.approve_draft(
            scope="browser-1",
            run_id=run_id,
            provider_approved=True,
            source_ids=["source-1"],
            profile={"skills": ["Python"]},
            instruction="Fail edit.",
            current_text=edited_text,
        )

    unchanged_text = "Dear Fictional Labs, I am interested in Python Engineer."
    with pytest.raises(
        ProviderUnavailable,
        match="unchanged draft",
    ):
        service.approve_draft(
            scope="browser-1",
            run_id=run_id,
            provider_approved=True,
            source_ids=["source-1"],
            profile={"skills": ["Python"]},
            instruction="Keep it unchanged.",
            current_text=unchanged_text,
        )

    after_unchanged = service.chat(
        scope="browser-1",
        run_id=run_id,
        question="Did the unchanged edit replace the draft?",
        provider_approved=True,
    )
    rolled_back_draft = after_unchanged["draft"]
    assert isinstance(rolled_back_draft, dict)
    assert rolled_back_draft["text"] == unchanged_text


def test_observations_are_sanitized_and_isolated() -> None:
    service = CompanyResearchService()
    run = service.create(
        scope="browser-observations",
        job_id=uuid4(),
        job_title="Engineer",
        company="Fictional Labs",
    )
    run_id = UUID(str(run["run_id"]))
    events = service.observations(
        scope="browser-observations",
        run_id=run_id,
    )
    assert events
    assert events[0]["stage"] == "initialize"
    assert events[0]["scope_hash"] != "browser-observations"
    assert "Fictional Labs" not in str(events)
    with pytest.raises(RunNotFound):
        service.observations(scope="other-browser", run_id=run_id)


def test_offline_grounding_evaluation_distinguishes_citations() -> None:
    supported = GroundingCase(
        case_id="supported",
        answer="Fictional Labs builds reporting tools.",
        citation_ids=("source-1",),
        supported_citation_ids=("source-1",),
    )
    unsupported = GroundingCase(
        case_id="unsupported",
        answer="The company has never lost a customer.",
        citation_ids=("source-99",),
        supported_citation_ids=("source-1",),
    )
    supported_result = evaluate_grounding(supported)
    unsupported_result = evaluate_grounding(unsupported)
    assert supported_result.passed
    assert supported_result.citation_precision == 1.0
    assert not unsupported_result.passed
    aggregate = evaluate_grounding_cases((supported, unsupported))
    assert aggregate["case_count"] == 2
    assert aggregate["unsupported_claim_count"] == 1


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        ("http://example.com/company", "scheme_not_allowed"),
        ("https://127.0.0.1/company", "private_or_non_public_address"),
        ("https://example.com@evil.example/company", "userinfo_not_allowed"),
        ("https://example.com:444/company", "port_not_allowed"),
    ],
)
def test_retrieval_url_policy_rejects_unsafe_urls(
    url: str,
    reason: str,
) -> None:
    class PublicResolver:
        def getaddrinfo(
            self, host: str, port: int, type: int
        ) -> list[tuple[int, int, int, str, tuple[str, int]]]:
            del port, type
            if host == "127.0.0.1":
                return [(0, 0, 0, "", ("127.0.0.1", 0))]
            return [(0, 0, 0, "", ("93.184.216.34", 0))]

    result = validate_source_url(url, resolver=PublicResolver())
    assert not result.allowed
    assert result.reason == reason


def test_concurrent_search_approvals_do_not_repeat_discovery() -> None:
    entered, release = Event(), Event()

    class BlockingSearch(FakeSearch):
        def discover(self, query: str) -> list[SearchSource]:
            entered.set()
            assert release.wait(timeout=5)
            return super().discover(query)

    search = BlockingSearch()
    service = CompanyResearchService(search=search)
    run = service.create(
        scope="browser", job_id=uuid4(), job_title="Engineer", company="A"
    )

    def approve() -> dict[str, object]:
        return service.approve_search(
            scope="browser",
            run_id=UUID(str(run["run_id"])),
            search_hash=str(run["search_hash"]),
            search_approval_version=1,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(approve)
        try:
            assert entered.wait(timeout=5)
            second = pool.submit(approve)
        finally:
            release.set()
        assert first.result(timeout=5)["status"] == "awaiting_source_approval"
        with pytest.raises(ApprovalRejected):
            second.result(timeout=5)
    assert len(search.queries) == 1


def test_slow_search_does_not_block_another_run() -> None:
    entered, release = Event(), Event()

    class BlockingSearch(FakeSearch):
        def discover(self, query: str) -> list[SearchSource]:
            entered.set()
            assert release.wait(timeout=5)
            return super().discover(query)

    service = CompanyResearchService(search=BlockingSearch())
    first = service.create(
        scope="one", job_id=uuid4(), job_title="Engineer", company="A"
    )
    second = service.create(
        scope="two", job_id=uuid4(), job_title="Engineer", company="B"
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = pool.submit(
            service.approve_search,
            scope="one",
            run_id=UUID(str(first["run_id"])),
            search_hash=str(first["search_hash"]),
            search_approval_version=1,
        )
        try:
            assert entered.wait(timeout=5)
            cancelled = pool.submit(
                service.cancel, scope="two", run_id=UUID(str(second["run_id"]))
            )
            assert cancelled.result(timeout=2)["status"] == "cancelled"
        finally:
            release.set()
        assert (
            pending.result(timeout=5)["status"] == "awaiting_source_approval"
        )


def test_generation_idempotency_replays_and_rejects_changed_payload() -> None:
    service = CompanyResearchService()
    run = service.create(
        scope="browser", job_id=uuid4(), job_title="Engineer", company="A"
    )
    run_id, key = UUID(str(run["run_id"])), uuid4()
    calls: list[int] = []

    def operation() -> dict[str, object]:
        calls.append(1)
        return {"result": "completed"}

    def request(scope: str, question: str) -> dict[str, object]:
        return service.generate_once(
            scope=scope,
            run_id=run_id,
            key=key,
            payload={"question": question},
            operation=operation,
        )

    assert request("browser", "hello") == {"result": "completed"}
    assert request("browser", "hello") == {"result": "completed"}
    assert len(calls) == 1
    with pytest.raises(ApprovalRejected, match="different request"):
        request("browser", "different")
    with pytest.raises(RunNotFound):
        request("other", "hello")


def test_generation_uncertain_outcome_is_not_repeated() -> None:
    service = CompanyResearchService()
    run = service.create(
        scope="browser", job_id=uuid4(), job_title="Engineer", company="A"
    )
    run_id, key = UUID(str(run["run_id"])), uuid4()
    calls: list[int] = []

    def operation() -> dict[str, object]:
        calls.append(1)
        raise ProviderUnavailable("Provider outcome unknown")

    for error in (ProviderUnavailable, ApprovalRejected):
        with pytest.raises(error):
            service.generate_once(
                scope="browser",
                run_id=run_id,
                key=key,
                payload={"question": "hello"},
                operation=operation,
            )
    assert len(calls) == 1


def test_empty_discovery_reports_no_results() -> None:
    class EmptySearch(FakeSearch):
        def discover(self, query: str) -> list[SearchSource]:
            return []

    service = CompanyResearchService(search=EmptySearch())
    run = service.create(
        scope="browser", job_id=uuid4(), job_title="Engineer", company="A"
    )
    result = service.approve_search(
        scope="browser",
        run_id=UUID(str(run["run_id"])),
        search_hash=str(run["search_hash"]),
        search_approval_version=1,
    )
    assert result["status"] == "failed"
    assert "No sources were found" in str(result["error"])
    assert result["retryable"] is False


def test_followup_receives_history_and_conversation_is_bounded() -> None:
    class RecordingGeneration(FakeGeneration):
        histories: list[tuple[dict[str, str], ...]] = []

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
            self.histories.append(history)
            return super().answer(
                question,
                evidence,
                cloud_approved=cloud_approved,
                history=history,
                provider=provider,
                model=model,
            )

    generation = RecordingGeneration()
    service = CompanyResearchService(
        search=FakeSearch(), retriever=FakeRetriever(), generation=generation
    )
    run = service.create(
        scope="browser", job_id=uuid4(), job_title="Engineer", company="A"
    )
    run_id = UUID(str(run["run_id"]))
    discovered = service.approve_search(
        scope="browser",
        run_id=run_id,
        search_hash=str(run["search_hash"]),
        search_approval_version=1,
    )
    service.approve_sources(
        scope="browser",
        run_id=run_id,
        source_ids=["source-1"],
        source_approval_version=int(
            str(discovered["source_approval_version"])
        ),
    )
    for i in range(20):
        service.chat(
            scope="browser",
            run_id=run_id,
            question=f"Question {i}",
            provider_approved=True,
        )
    assert generation.histories[1][0]["question"] == "Question 0"
    assert len(generation.histories[-1]) == 5
    with pytest.raises(CompanyResearchError, match="Conversation limit"):
        service.chat(
            scope="browser",
            run_id=run_id,
            question="One more",
            provider_approved=True,
        )


def test_unapproved_or_empty_source_selection_never_retrieves() -> None:
    retriever = FakeRetriever()
    service = CompanyResearchService(search=FakeSearch(), retriever=retriever)
    run = service.create(
        scope="browser", job_id=uuid4(), job_title="Engineer", company="A"
    )
    run_id = UUID(str(run["run_id"]))
    service.approve_search(
        scope="browser",
        run_id=run_id,
        search_hash=str(run["search_hash"]),
        search_approval_version=1,
    )
    for source_ids in ([], ["unapproved"], ["source-1", "source-1"]):
        with pytest.raises(ApprovalRejected):
            service.approve_sources(
                scope="browser",
                run_id=run_id,
                source_ids=source_ids,
                source_approval_version=2,
            )
    assert retriever.source_ids == []


def test_retrieved_evidence_must_match_approved_source() -> None:
    class ChangedSource(FakeRetriever):
        def retrieve(self, source: SearchSource) -> RetrievedEvidence:
            item = super().retrieve(source)
            return RetrievedEvidence(
                source_id=item.source_id,
                title=item.title,
                url="https://other.example.test/",
                provider=item.provider,
                retrieved_at=item.retrieved_at,
                excerpt=item.excerpt,
            )

    service = CompanyResearchService(
        search=FakeSearch(), retriever=ChangedSource()
    )
    run = service.create(
        scope="browser", job_id=uuid4(), job_title="Engineer", company="A"
    )
    run_id = UUID(str(run["run_id"]))
    service.approve_search(
        scope="browser",
        run_id=run_id,
        search_hash=str(run["search_hash"]),
        search_approval_version=1,
    )
    result = service.approve_sources(
        scope="browser",
        run_id=run_id,
        source_ids=["source-1"],
        source_approval_version=2,
    )
    assert result["status"] == "failed"
    assert result["evidence"] == []
    with pytest.raises(CompanyResearchError):
        service.retry(scope="browser", run_id=run_id)


def test_uncertain_discovery_failure_cannot_be_retried() -> None:
    class UncertainSearch:
        calls = 0

        def discover(self, query: str) -> list[SearchSource]:
            self.calls += 1
            raise ProviderUnavailable("The request outcome is unknown.")

    search = UncertainSearch()
    service = CompanyResearchService(search=search)
    run = service.create(
        scope="browser", job_id=uuid4(), job_title="Engineer", company="A"
    )
    run_id = UUID(str(run["run_id"]))
    result = service.approve_search(
        scope="browser",
        run_id=run_id,
        search_hash=str(run["search_hash"]),
        search_approval_version=1,
    )
    assert result["status"] == "failed"
    with pytest.raises(CompanyResearchError):
        service.retry(scope="browser", run_id=run_id)
    assert search.calls == 1


def test_observation_snapshot_is_isolated_and_available_during_search() -> (
    None
):
    started = Event()
    release = Event()

    class BlockingSearch(FakeSearch):
        def discover(self, query: str) -> list[SearchSource]:
            started.set()
            assert release.wait(5)
            return super().discover(query)

    service = CompanyResearchService(search=BlockingSearch())
    run = service.create(
        scope="browser-1", job_id=uuid4(), job_title="Engineer", company="Lab"
    )
    run_id = UUID(str(run["run_id"]))
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(
            service.approve_search,
            scope="browser-1",
            run_id=run_id,
            search_hash=str(run["search_hash"]),
            search_approval_version=int(str(run["search_approval_version"])),
        )
        try:
            assert started.wait(5)
            events = service.observation_snapshot(
                scope="browser-1", run_id=run_id
            )
            assert events[-1]["stage"] == "search"
            assert events[-1]["outcome"] == "started"
            with pytest.raises(RunNotFound):
                service.observation_snapshot(scope="browser-2", run_id=run_id)
        finally:
            release.set()
        future.result(timeout=5)
    service.cancel(scope="browser-1", run_id=run_id)
    with pytest.raises(RunNotFound):
        service.observation_snapshot(scope="browser-1", run_id=run_id)


def test_progress_records_unexpected_search_failure_without_details(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = CompanyResearchService()
    run = service.create(
        scope="browser-1", job_id=uuid4(), job_title="Engineer", company="Lab"
    )
    run_id = UUID(str(run["run_id"]))

    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("sensitive provider detail")

    monkeypatch.setattr(service._graph, "invoke", fail)
    with pytest.raises(RuntimeError):
        service.approve_search(
            scope="browser-1",
            run_id=run_id,
            search_hash=str(run["search_hash"]),
            search_approval_version=int(str(run["search_approval_version"])),
        )
    events = service.observation_snapshot(scope="browser-1", run_id=run_id)
    assert events[-1]["outcome"] == "failed"
    assert "sensitive provider detail" not in str(events)
