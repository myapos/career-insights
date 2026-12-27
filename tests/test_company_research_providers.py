"""Offline contract tests for company-research provider boundaries."""

import hashlib
import json
import socket
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import UUID, uuid4

import httpx
import pytest

from careersignal.company_research import (
    ApprovalRejected,
    CompanyResearchError,
    CompanyResearchService,
    ProviderUnavailable,
    SearchSource,
)
from careersignal.company_research_providers import (
    MAX_RESPONSE_BYTES,
    CompanyResearchProvider,
    ProviderName,
    configured_company_research_service,
)

URL = "https://example.test/company"
OTHER_URL = "https://other.test/company"


class PublicResolver:
    def getaddrinfo(
        self, host: str, port: int, *, type: int
    ) -> list[tuple[int, int, int, str, tuple[str, int]]]:
        return [(socket.AF_INET, type, 0, "", ("93.184.216.34", port))]


class PrivateResolver:
    def getaddrinfo(
        self, host: str, port: int, *, type: int
    ) -> list[tuple[int, int, int, str, tuple[str, int]]]:
        return [(socket.AF_INET, type, 0, "", ("127.0.0.1", port))]


def test_slow_provider_operation_does_not_block_another_session() -> None:
    entered, release = Event(), Event()
    with httpx.Client() as client:
        provider = CompanyResearchProvider(
            provider="tavily", api_key="fixture", client=client, dry_run=False
        )

        def blocked() -> tuple[str, None]:
            entered.set()
            assert release.wait(timeout=5)
            return "first", None

        def execute(session: str, action: object) -> str:
            return provider._execute_operation(
                session_id=session,
                operation_key="key",
                endpoint="search",
                target_hosts=(),
                execute=action,  # type: ignore[arg-type]
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(execute, "first", blocked)
            try:
                assert entered.wait(timeout=5)
                second = pool.submit(
                    execute, "second", lambda: ("second", None)
                )
                assert second.result(timeout=2) == "second"
                provider.clear_session("second")
            finally:
                release.set()
            assert first.result(timeout=5) == "first"


@pytest.mark.parametrize("provider", ["tavily", "exa"])
def test_provider_calls_are_gated_and_attributed(
    provider: ProviderName,
) -> None:
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/search":
            result = {"url": URL, "title": "Fictional company"}
            other = {"url": OTHER_URL, "title": "Another source"}
            if provider == "tavily":
                result["content"] = "A fictional company."
                other["content"] = "A second fictional source."
            return httpx.Response(200, json={"results": [result, other]})
        return httpx.Response(
            200,
            json={"results": [{"url": OTHER_URL, "text": "Cached evidence."}]},
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        adapter = CompanyResearchProvider(
            provider=provider,
            api_key="fixture-key",
            client=client,
            dry_run=False,
            resolver=PublicResolver(),
        )
        service = CompanyResearchService(
            search=adapter, retriever=adapter, provider_id=provider
        )
        run = service.create(
            scope="fixture",
            job_id=uuid4(),
            job_title="Engineer",
            company="Fictional",
        )
        assert run["provider"] == provider
        assert requests == []
        run_id = UUID(str(run["run_id"]))
        with pytest.raises(ApprovalRejected):
            service.approve_search(
                scope="fixture",
                run_id=run_id,
                search_hash="wrong",
                search_approval_version=1,
            )
        assert requests == []
        discovery = service.approve_search(
            scope="fixture",
            run_id=run_id,
            search_hash=str(run["search_hash"]),
            search_approval_version=1,
        )
        assert len(requests) == 1
        search_request = requests[0]
        payload = json.loads(search_request.content)
        assert payload["query"] == '"Fictional" company research'
        if provider == "tavily":
            assert search_request.url.host == "api.tavily.com"
            assert search_request.headers["authorization"] == (
                "Bearer fixture-key"
            )
            assert "include_domains" not in payload
            assert payload["max_age_hours"] == -1
            assert payload["include_raw_content"] is False
            assert payload["include_answer"] is False
        else:
            assert search_request.url.host == "api.exa.ai"
            assert search_request.headers["x-api-key"] == "fixture-key"
            assert "includeDomains" not in payload
            assert payload["type"] == "lite"
            assert "contents" not in payload
            assert "summary" not in payload
        sources = discovery["sources"]
        assert isinstance(sources, list)
        assert [source["url"] for source in sources] == [URL, OTHER_URL]
        source_id = sources[1]["source_id"]
        with pytest.raises(ApprovalRejected):
            service.approve_sources(
                scope="fixture",
                run_id=run_id,
                source_ids=["unapproved"],
                source_approval_version=2,
            )
        assert len(requests) == 1
        completed = service.approve_sources(
            scope="fixture",
            run_id=run_id,
            source_ids=[source_id],
            source_approval_version=2,
        )
        assert completed["status"] == "ready"
        evidence = completed["evidence"]
        assert isinstance(evidence, list)
        assert evidence[0]["url"] == OTHER_URL
        assert evidence[0]["provider"] == provider
        assert evidence[0]["source_id"] == source_id
        audit_events = completed["audit_events"]
        assert isinstance(audit_events, list)
        assert audit_events[0]["session_id"] == str(run_id)
        assert audit_events[0]["provider"] == provider
        assert audit_events[0]["endpoint"] == "/search"
        assert audit_events[0]["mode"] == "live"
        assert audit_events[0]["outcome"] == "succeeded"
        assert audit_events[0]["target_hosts"] == []
        assert "query" not in audit_events[0]
        assert "fixture-key" not in str(audit_events)
        if provider == "tavily":
            assert len(requests) == 1
            assert evidence[0]["excerpt"] == "A second fictional source."
        else:
            assert len(requests) == 2
            assert requests[1].url.path == "/contents"
            contents_payload = json.loads(requests[1].content)
            assert contents_payload["urls"] == [OTHER_URL]
            assert contents_payload["maxAgeHours"] == -1
            assert "summary" not in contents_payload
            assert evidence[0]["excerpt"] == "Cached evidence."
            assert audit_events[1]["target_hosts"] == ["other.test"]


def test_dry_run_never_sends_a_request() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise AssertionError("Unexpected network request")

    with httpx.Client(transport=httpx.MockTransport(fail)) as client:
        adapter = CompanyResearchProvider(
            provider="tavily",
            api_key="fixture-key",
            client=client,
        )
        with pytest.raises(ProviderUnavailable, match="dry-run"):
            adapter.discover("company")
        event = adapter.audit_events("direct")[0]
        assert event["mode"] == "dry_run"
        assert event["outcome"] == "dry_run"
        assert event["endpoint"] == "/search"


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(429, text="private provider details"),
        httpx.Response(
            200,
            content=b"not json",
            headers={"content-type": "application/json"},
        ),
        httpx.Response(200, json={"results": [{"url": URL}]}),
        httpx.Response(
            200,
            json={"results": [{"url": URL, "title": "X", "text": "extra"}]},
        ),
        httpx.Response(
            200,
            content=b"x" * (MAX_RESPONSE_BYTES + 1),
            headers={"content-type": "application/json"},
        ),
    ],
)
def test_invalid_responses_fail_without_fallback_or_sensitive_errors(
    response: httpx.Response,
) -> None:
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return response

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        adapter = CompanyResearchProvider(
            provider="tavily",
            api_key="fixture-key",
            client=client,
            dry_run=False,
            resolver=PublicResolver(),
        )
        with pytest.raises(ProviderUnavailable) as error:
            adapter.discover("fictional query")
        assert not error.value.retryable
        assert "fixture-key" not in str(error.value)
        assert "fictional query" not in str(error.value)
        assert "private provider details" not in str(error.value)
        assert len(requests) == 1
        assert requests[0].url.host == "api.tavily.com"


def test_timeout_has_unknown_outcome_and_is_not_retried() -> None:
    calls = 0

    def timeout(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("private details", request=request)

    with httpx.Client(transport=httpx.MockTransport(timeout)) as client:
        adapter = CompanyResearchProvider(
            provider="exa",
            api_key="fixture-key",
            client=client,
            dry_run=False,
            resolver=PublicResolver(),
        )
        with pytest.raises(ProviderUnavailable) as error:
            adapter.discover("query")
        assert not error.value.retryable
        assert "private details" not in str(error.value)
        assert calls == 1


@pytest.mark.parametrize(
    "url",
    [
        "http://example.test/",
        "https://127.0.0.1/",
        "https://service.localhost/",
        "https://user@example.test/",
    ],
)
def test_discovery_rejects_unsafe_urls(url: str) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"results": [{"url": url, "title": "Unsafe source"}]}
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        adapter = CompanyResearchProvider(
            provider="tavily",
            api_key="fixture-key",
            client=client,
            dry_run=False,
        )
        with pytest.raises(
            ProviderUnavailable, match="search result is invalid"
        ):
            adapter.discover("company")


def test_redirected_sources_are_rejected() -> None:
    calls = 0

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={"results": [{"url": "https://other.test/", "text": "X"}]},
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        adapter = CompanyResearchProvider(
            provider="exa",
            api_key="fixture-key",
            client=client,
            dry_run=False,
            resolver=PublicResolver(),
        )
        approved = SearchSource("1", "Title", URL, "exa", "")
        with pytest.raises(ProviderUnavailable, match="approved URL"):
            adapter.retrieve(approved)
        assert calls == 1


@pytest.mark.parametrize(
    "url",
    [
        "http://example.test/company",
        "https://example.test:444/company",
        "https://user@example.test/company",
        "https://example.test/company#fragment",
        "https://service.localhost/company",
        "https://127.0.0.1/company",
    ],
)
def test_unpermitted_source_urls_never_reach_provider(url: str) -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise AssertionError("Unexpected network request")

    with httpx.Client(transport=httpx.MockTransport(fail)) as client:
        adapter = CompanyResearchProvider(
            provider="exa",
            api_key="fixture-key",
            client=client,
            dry_run=False,
        )
        with pytest.raises(ProviderUnavailable, match="permitted scope"):
            adapter.retrieve(SearchSource("1", "Title", url, "exa", ""))


def test_provider_binding_and_failed_approval_never_switch_providers() -> None:
    calls: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url.host))
        return httpx.Response(429)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        tavily = CompanyResearchProvider(
            provider="tavily",
            api_key="fixture-key",
            client=client,
            dry_run=False,
        )
        with pytest.raises(ValueError, match="match the approval"):
            CompanyResearchService(
                search=tavily, retriever=tavily, provider_id="exa"
            )
        with pytest.raises(ValueError, match="match the approval"):
            CompanyResearchService(search=tavily, retriever=tavily)
        service = CompanyResearchService(
            search=tavily, retriever=tavily, provider_id="tavily"
        )
        run = service.create(
            scope="fixture", job_id=uuid4(), job_title="X", company="X"
        )
        run_id = UUID(str(run["run_id"]))
        result = service.approve_search(
            scope="fixture",
            run_id=run_id,
            search_hash=str(run["search_hash"]),
            search_approval_version=1,
        )
        assert result["status"] == "failed"
        with pytest.raises(CompanyResearchError, match="not in a retryable"):
            service.retry(scope="fixture", run_id=run_id)
        assert calls == ["api.tavily.com"]


def test_provider_changed_after_proposal_never_receives_query() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise AssertionError("Unexpected network request")

    with httpx.Client(transport=httpx.MockTransport(fail)) as client:
        adapter = CompanyResearchProvider(
            provider="tavily",
            api_key="fixture-key",
            client=client,
            dry_run=False,
        )
        service = CompanyResearchService(
            search=adapter, retriever=adapter, provider_id="tavily"
        )
        run = service.create(
            scope="fixture", job_id=uuid4(), job_title="X", company="X"
        )
        adapter.provider = "exa"
        result = service.approve_search(
            scope="fixture",
            run_id=UUID(str(run["run_id"])),
            search_hash=str(run["search_hash"]),
            search_approval_version=1,
        )
        assert result["status"] == "failed"
        assert result["error"] == "Provider no longer matches the approval."


def test_successful_operations_are_idempotent_per_research_session() -> None:
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "url": URL,
                        "title": "Fictional company",
                        "content": "Short attributed snippet.",
                    }
                ],
                "credits_used": 2,
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        adapter = CompanyResearchProvider(
            provider="tavily",
            api_key="fixture-key",
            client=client,
            dry_run=False,
        )
        first = adapter.discover_for_session(
            "fictional company", session_id="session-one"
        )
        replay = adapter.discover_for_session(
            "fictional company", session_id="session-one"
        )
        other_session = adapter.discover_for_session(
            "fictional company", session_id="session-two"
        )
        assert len(requests) == 2
        assert first == replay
        assert first != other_session
        first_events = adapter.audit_events("session-one")
        assert [event["outcome"] for event in first_events] == [
            "succeeded",
            "idempotent_replay",
        ]
        assert (
            first_events[0]["operation_key"]
            == first_events[1]["operation_key"]
        )
        payload = json.loads(requests[0].content)
        canonical = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        )
        expected_key = hashlib.sha256(
            f"session-one\nsearch\ntavily\n{canonical}".encode()
        ).hexdigest()
        assert first_events[0]["operation_key"] == expected_key
        assert first_events[0]["credits_used"] == 2
        assert first_events[1]["credits_used"] is None

        adapter.clear_session("session-one")
        assert adapter.audit_events("session-one") == []
        adapter.discover_for_session(
            "fictional company", session_id="session-one"
        )
        assert len(requests) == 3


def test_exa_contents_is_dns_checked_and_idempotent_after_approval() -> None:
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200, json={"results": [{"url": URL, "text": "Cached evidence."}]}
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        adapter = CompanyResearchProvider(
            provider="exa",
            api_key="fixture-key",
            client=client,
            dry_run=False,
            resolver=PublicResolver(),
        )
        source = SearchSource("source-1", "Title", URL, "exa", "")
        first = adapter.retrieve_for_session(source, session_id="research-run")
        replay = adapter.retrieve_for_session(
            source, session_id="research-run"
        )
        assert first == replay
        assert len(requests) == 1
        assert requests[0].url.path == "/contents"
        events = adapter.audit_events("research-run")
        assert [event["outcome"] for event in events] == [
            "succeeded",
            "idempotent_replay",
        ]
        assert events[0]["target_hosts"] == ["example.test"]


def test_exa_contents_rejects_private_dns_before_provider_request() -> None:
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"results": []})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        adapter = CompanyResearchProvider(
            provider="exa",
            api_key="fixture-key",
            client=client,
            dry_run=False,
            resolver=PrivateResolver(),
        )
        source = SearchSource("source-1", "Title", URL, "exa", "")
        with pytest.raises(ProviderUnavailable, match="safety checks"):
            adapter.retrieve_for_session(source, session_id="research-run")
        assert requests == []
        events = adapter.audit_events("research-run")
        assert events[0]["mode"] == "live"
        assert events[0]["outcome"] == "failed"


def test_research_defaults_to_dry_run_and_live_calls_stay_approved() -> None:
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/search":
            return httpx.Response(
                200, json={"results": [{"url": URL, "title": "Company"}]}
            )
        return httpx.Response(
            200, json={"results": [{"url": URL, "text": "Evidence."}]}
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        dry_run_service = configured_company_research_service(
            environ={"EXA_API_KEY": "fixture-key"},
            client=client,
        )
        dry_run = dry_run_service.create(
            scope="fixture",
            job_id=uuid4(),
            job_title="Engineer",
            company="Fictional",
        )
        dry_run_result = dry_run_service.approve_search(
            scope="fixture",
            run_id=UUID(str(dry_run["run_id"])),
            search_hash=str(dry_run["search_hash"]),
            search_approval_version=1,
        )
        assert dry_run_result["status"] == "failed"
        dry_run_audit = dry_run_result["audit_events"]
        assert isinstance(dry_run_audit, list)
        assert dry_run_audit[0]["mode"] == "dry_run"
        assert requests == []

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        live_service = configured_company_research_service(
            environ={
                "CAREERSIGNAL_LIVE_RESEARCH_ENABLED": "true",
                "CAREERSIGNAL_LIVE_RESEARCH_PROVIDER": "exa",
                "EXA_API_KEY": "fixture-key",
            },
            client=client,
            resolver=PublicResolver(),
        )
        run = live_service.create(
            scope="fixture",
            job_id=uuid4(),
            job_title="Engineer",
            company="Fictional",
        )
        assert requests == []
        discovery = live_service.approve_search(
            scope="fixture",
            run_id=UUID(str(run["run_id"])),
            search_hash=str(run["search_hash"]),
            search_approval_version=1,
        )
        assert discovery["status"] == "awaiting_source_approval"
        assert len(requests) == 1
        sources = discovery["sources"]
        assert isinstance(sources, list)
        completed = live_service.approve_sources(
            scope="fixture",
            run_id=UUID(str(run["run_id"])),
            source_ids=[sources[0]["source_id"]],
            source_approval_version=2,
        )
        assert completed["status"] == "ready"
        assert len(requests) == 2
        assert requests[1].url.path == "/contents"
        audit_events = completed["audit_events"]
        assert isinstance(audit_events, list)
        assert [event["endpoint"] for event in audit_events] == [
            "/search",
            "/contents",
        ]
        adapter = live_service.search
        assert isinstance(adapter, CompanyResearchProvider)
        run_id = str(run["run_id"])
        live_service.clear(scope="fixture", run_id=UUID(run_id))
        assert adapter.audit_events(run_id) == []


def test_live_flag_requires_provider_key() -> None:
    with httpx.Client() as client:
        with pytest.raises(ValueError, match="API key is required"):
            configured_company_research_service(
                environ={
                    "CAREERSIGNAL_LIVE_RESEARCH_ENABLED": "true",
                },
                client=client,
            )
