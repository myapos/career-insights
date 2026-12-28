import importlib.util
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "benchmarks"
    / "validate_providers.py"
)
spec = importlib.util.spec_from_file_location("company_benchmark", SCRIPT)
assert spec is not None and spec.loader is not None
benchmark = importlib.util.module_from_spec(spec)
spec.loader.exec_module(benchmark)


def test_fixture_and_documented_search_settings() -> None:
    companies = benchmark.load_companies()
    assert len(companies) == 10
    assert [c["category"] for c in companies].count("small") == 3
    tavily = benchmark.search_request("tavily", "Stripe overview products")
    assert tavily["include_raw_content"] is False
    assert tavily["include_answer"] is False
    assert tavily["search_depth"] == "basic"
    assert tavily["max_results"] == 5
    exa = benchmark.search_request("exa", "Stripe overview products")
    assert exa["type"] == "auto"
    assert exa["numResults"] == 5
    assert "contents" not in exa


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://stripe.com/about", True),
        ("https://blog.stripe.com/post", True),
        ("https://stripe.com.evil.example/", False),
        ("https://stripe.com@evil.example/", False),
        ("http://stripe.com/", False),
        ("https://stripe.com:444/", False),
    ],
)
def test_only_https_official_domains_are_selected(
    url: str, expected: bool
) -> None:
    assert benchmark.official_url(url, "stripe.com") is expected


def test_approval_reprompts_on_unrecognized_input(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    answers = iter(["", "yess", "  YES  ", "no"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    assert benchmark.approve("Review sources") is True
    assert benchmark.approve("Review sources") is False
    assert capsys.readouterr().out.count("Please enter 'yes' or 'no'.") == 2


def completed_searches(company: str) -> list[dict[str, Any]]:
    return [
        {
            "query": template.format(company=company),
            "status": "completed",
            "results": [
                {
                    "url": f"https://stripe.com/page-{index}",
                    "title": f"Page {index}",
                    "snippet_length": 20,
                }
            ],
        }
        for index, template in enumerate(benchmark.TEMPLATES)
    ]


def run_one(
    client: httpx.Client | None,
    state: dict[str, Any],
    company: dict[str, str],
    provider: str,
    key: str,
) -> None:
    benchmark.run_benchmark(client, state, [company], {provider: key})


def test_resume_discloses_missing_snippets_without_repeating_searches(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    company = {"name": "Stripe", "domain": "stripe.com"}
    state = {
        "sessions": {
            "tavily:stripe.com": {
                "company": "Stripe",
                "domain": "stripe.com",
                "provider": "tavily",
                "searches": completed_searches("Stripe"),
            }
        }
    }
    answers = iter(["yes"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    checkpoints = []
    monkeypatch.setattr(
        benchmark, "save", lambda data: checkpoints.append(json.dumps(data))
    )
    calls = []

    def fake_post(
        client: httpx.Client | None,
        provider: str,
        endpoint: str,
        key: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        calls.append((endpoint, payload))
        return {
            "results": [
                {"url": url, "raw_content": "PRIVATE FULL TEXT"}
                for url in payload["urls"]
            ]
        }

    monkeypatch.setattr(benchmark, "post_json", fake_post)
    run_one(None, state, company, "tavily", "fake-key")

    assert len(calls) == 1
    assert calls[0][0] == "/extract"
    assert calls[0][1]["urls"] == [
        "https://stripe.com/page-0",
        "https://stripe.com/page-1",
        "https://stripe.com/page-2",
    ]
    assert capsys.readouterr().out.count("Snippet unavailable.") == 3
    assert all("PRIVATE FULL TEXT" not in snapshot for snapshot in checkpoints)


def test_resume_can_decline_urls_without_saved_snippets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    company = {"name": "Stripe", "domain": "stripe.com"}
    state = {
        "sessions": {
            "tavily:stripe.com": {
                "company": "Stripe",
                "domain": "stripe.com",
                "provider": "tavily",
                "searches": completed_searches("Stripe"),
            }
        }
    }
    answers = iter(["no"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    monkeypatch.setattr(benchmark, "save", lambda _: None)
    calls = []
    monkeypatch.setattr(
        benchmark, "post_json", lambda *args: calls.append(args)
    )
    with pytest.raises(benchmark.BenchmarkError, match="approval declined"):
        run_one(None, state, company, "tavily", "fake-key")
    assert calls == []
    assert "extraction" not in state["sessions"]["tavily:stripe.com"]


def test_partial_resume_only_runs_remaining_searches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    company = {"name": "Stripe", "domain": "stripe.com"}
    state = {
        "sessions": {
            "tavily:stripe.com": {
                "company": "Stripe",
                "domain": "stripe.com",
                "provider": "tavily",
                "searches": completed_searches("Stripe")[:2],
            }
        }
    }
    answers = iter(["yes", "yes"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    monkeypatch.setattr(benchmark, "save", lambda _: None)
    calls = []

    def fake_post(
        client: httpx.Client | None,
        provider: str,
        endpoint: str,
        key: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        calls.append(endpoint)
        if endpoint == "/search":
            return {
                "results": [
                    {
                        "url": "https://stripe.com/new",
                        "title": "New",
                        "content": "new snippet",
                    }
                ]
            }
        return {"results": []}

    monkeypatch.setattr(benchmark, "post_json", fake_post)
    run_one(None, state, company, "tavily", "fake-key")
    assert calls == ["/search", "/search", "/extract"]


def test_exa_resume_without_repeating_searches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    company = {"name": "Stripe", "domain": "stripe.com"}
    state = {
        "sessions": {
            "exa:stripe.com": {
                "company": "Stripe",
                "domain": "stripe.com",
                "provider": "exa",
                "searches": completed_searches("Stripe"),
            }
        }
    }
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    monkeypatch.setattr(benchmark, "save", lambda _: None)
    calls = []

    def fake_post(
        client: httpx.Client | None,
        provider: str,
        endpoint: str,
        key: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        calls.append(endpoint)
        return {"results": []}

    monkeypatch.setattr(benchmark, "post_json", fake_post)
    run_one(None, state, company, "exa", "fake-key")
    assert calls == ["/contents"]


def test_batch_approval_shows_every_query_and_url_before_requests(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    companies = [
        {"name": "Stripe", "domain": "stripe.com"},
        {"name": "Shopify", "domain": "shopify.com"},
    ]
    calls: list[tuple[str, str, dict[str, Any]]] = []
    approvals: list[tuple[str, int, str]] = []
    monkeypatch.setattr(benchmark, "save", lambda _: None)

    def fake_approve(message: str) -> bool:
        approvals.append((message, len(calls), capsys.readouterr().out))
        return True

    def fake_post(
        client: httpx.Client | None,
        provider: str,
        endpoint: str,
        key: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        calls.append((provider, endpoint, payload))
        if endpoint == "/search":
            domain = (
                "stripe.com"
                if payload["query"].startswith("Stripe")
                else "shopify.com"
            )
            result = {"url": f"https://{domain}/about", "title": "About"}
            if provider == "tavily":
                result["content"] = "Example snippet"
            return {"results": [result]}
        return {"results": []}

    monkeypatch.setattr(benchmark, "approve", fake_approve)
    monkeypatch.setattr(benchmark, "post_json", fake_post)
    state: dict[str, Any] = {"sessions": {}}
    benchmark.run_benchmark(
        None, state, companies, {"tavily": "fake", "exa": "fake"}
    )

    assert [count for _, count, _ in approvals] == [0, 16]
    search_output = approvals[0][2]
    for company in companies:
        for provider in ("tavily", "exa"):
            assert f"{company['name']} / {provider}:" in search_output
        for template in benchmark.TEMPLATES:
            assert template.format(company=company["name"]) in search_output
    extraction_output = approvals[1][2]
    for company in companies:
        for provider in ("tavily", "exa"):
            assert f"{company['name']} / {provider}:" in extraction_output
        assert f"https://{company['domain']}/about" in extraction_output
    assert "Snippet: Example snippet" in extraction_output
    assert "Snippet unavailable." in extraction_output
    assert [endpoint for _, endpoint, _ in calls] == ["/search"] * 16 + [
        "/extract",
        "/contents",
        "/extract",
        "/contents",
    ]
    assert "Example snippet" not in json.dumps(state)


def test_requires_approvals_and_purges_raw_text(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    company = {"name": "Stripe", "domain": "stripe.com"}
    state = {"version": 1, "sessions": {}}
    calls = []
    checkpoints = []
    approvals = []

    def fake_post(
        client: httpx.Client | None,
        provider: str,
        endpoint: str,
        key: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        calls.append((endpoint, payload))
        if endpoint == "/search":
            index = len(calls)
            return {
                "results": [
                    {
                        "url": f"https://stripe.com/page-{index}",
                        "title": "Company page",
                        "content": "synthetic snippet",
                    },
                    {
                        "url": "https://stripe.com.evil.example/",
                        "title": "Unrelated",
                        "content": "other snippet",
                    },
                ]
            }
        return {
            "results": [
                {"url": url, "raw_content": "SECRET RAW PAGE TEXT"}
                for url in payload["urls"]
            ]
        }

    def fake_approve(message: str) -> bool:
        approvals.append((message, len(calls)))
        return True

    monkeypatch.setattr(benchmark, "post_json", fake_post)
    monkeypatch.setattr(benchmark, "approve", fake_approve)
    monkeypatch.setattr(
        benchmark, "save", lambda data: checkpoints.append(json.dumps(data))
    )
    run_one(None, state, company, "tavily", "fake-key")

    assert [endpoint for endpoint, _ in calls] == ["/search"] * 4 + [
        "/extract"
    ]
    assert [count for _, count in approvals] == [0, 4]
    extracted = calls[-1][1]["urls"]
    assert extracted == [
        "https://stripe.com/page-1",
        "https://stripe.com/page-2",
        "https://stripe.com/page-3",
    ]
    assert "Snippet: synthetic snippet" in capsys.readouterr().out
    assert all("SECRET RAW PAGE TEXT" not in item for item in checkpoints)
    assert all("synthetic snippet" not in item for item in checkpoints)
    assert "SECRET RAW PAGE TEXT" not in json.dumps(state)


def test_declined_search_never_calls_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(benchmark, "approve", lambda _: False)
    calls = []
    monkeypatch.setattr(
        benchmark, "post_json", lambda *args: calls.append(args)
    )
    with pytest.raises(benchmark.BenchmarkError, match="approval declined"):
        run_one(
            None,
            {"sessions": {}},
            {"name": "Stripe", "domain": "stripe.com"},
            "tavily",
            "fake-key",
        )
    assert calls == []


def test_uncertain_request_is_not_retried(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    company = {"name": "Stripe", "domain": "stripe.com"}
    state: dict[str, Any] = {"sessions": {}}
    calls = []
    monkeypatch.setattr(benchmark, "approve", lambda _: True)
    monkeypatch.setattr(benchmark, "save", lambda _: None)

    def fail(*args: object) -> None:
        calls.append(args)
        raise benchmark.BenchmarkError("request failed")

    monkeypatch.setattr(benchmark, "post_json", fail)
    with pytest.raises(benchmark.BenchmarkError, match="request failed"):
        run_one(None, state, company, "exa", "fake-key")
    with pytest.raises(benchmark.BenchmarkError, match="do not retry"):
        run_one(None, state, company, "exa", "fake-key")
    assert len(calls) == 1


def test_uncertain_extraction_stops_before_new_searches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = {
        "sessions": {
            "exa:stripe.com": {
                "company": "Stripe",
                "domain": "stripe.com",
                "provider": "exa",
                "searches": completed_searches("Stripe"),
                "extraction": {"status": "started"},
            }
        }
    }
    monkeypatch.setattr(
        benchmark, "post_json", lambda *args: pytest.fail("Unexpected request")
    )
    with pytest.raises(benchmark.BenchmarkError, match="do not retry"):
        benchmark.run_benchmark(
            None,
            state,
            [
                {"name": "Shopify", "domain": "shopify.com"},
                {"name": "Stripe", "domain": "stripe.com"},
            ],
            {"exa": "fake"},
        )


def test_declined_extraction_makes_no_contents_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    company = {"name": "Stripe", "domain": "stripe.com"}
    calls = []
    approvals = iter([True, False])
    monkeypatch.setattr(benchmark, "approve", lambda _: next(approvals))
    monkeypatch.setattr(benchmark, "save", lambda _: None)

    def fake_post(
        client: httpx.Client | None,
        provider: str,
        endpoint: str,
        key: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        calls.append((endpoint, payload))
        return {
            "results": [{"url": "https://stripe.com/about", "title": "About"}]
        }

    monkeypatch.setattr(benchmark, "post_json", fake_post)
    with pytest.raises(benchmark.BenchmarkError, match="approval declined"):
        run_one(None, {"sessions": {}}, company, "exa", "fake-key")
    assert [endpoint for endpoint, _ in calls] == ["/search"] * 4
    assert all("contents" not in payload for _, payload in calls)


def test_exa_extraction_uses_only_approved_urls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    company = {"name": "Stripe", "domain": "stripe.com"}
    state: dict[str, Any] = {"sessions": {}}
    calls = []
    monkeypatch.setattr(benchmark, "approve", lambda _: True)
    monkeypatch.setattr(benchmark, "save", lambda _: None)

    def fake_post(
        client: httpx.Client | None,
        provider: str,
        endpoint: str,
        key: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        calls.append((endpoint, payload))
        if endpoint == "/search":
            return {
                "results": [
                    {"url": "https://stripe.com/about", "title": "About"}
                ]
            }
        return {
            "results": [
                {"url": "https://stripe.com/about", "text": "PRIVATE TEXT"}
            ]
        }

    monkeypatch.setattr(benchmark, "post_json", fake_post)
    run_one(None, state, company, "exa", "fake-key")
    endpoint, payload = calls[-1]
    assert endpoint == "/contents"
    assert payload == {
        "urls": ["https://stripe.com/about"],
        "text": True,
        "livecrawl": "fallback",
    }
    assert "PRIVATE TEXT" not in json.dumps(state)


def test_exa_rejects_unexpected_search_content() -> None:
    body = {
        "results": [
            {
                "url": "https://stripe.com",
                "title": "Stripe",
                "content": "unexpected full content",
            }
        ]
    }
    with pytest.raises(benchmark.BenchmarkError, match="Unexpected content"):
        benchmark.search_results("exa", body)


def test_fixture_rejects_unapproved_company(tmp_path: Path) -> None:
    companies = benchmark.load_companies()
    companies[0]["name"] = "Some person and work history"
    path = tmp_path / "companies.json"
    path.write_text(json.dumps(companies), encoding="utf-8")
    with pytest.raises(benchmark.BenchmarkError, match="Invalid company"):
        benchmark.load_companies(path)


def test_rate_limit_is_explicit_and_does_not_expose_key() -> None:
    client = httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(429))
    )
    with pytest.raises(benchmark.BenchmarkError) as error:
        benchmark.post_json(client, "tavily", "/search", "secret-key", {})
    assert "429" in str(error.value)
    assert "secret-key" not in str(error.value)


def test_oversized_response_is_rejected_without_retry() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(
            200, content=b"x" * (benchmark.MAX_RESPONSE_BYTES + 1)
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(benchmark.BenchmarkError, match="too large"):
        benchmark.post_json(client, "exa", "/search", "fake-key", {})
    assert len(calls) == 1


def test_keys_are_read_from_explicit_file_without_exposing_them(
    tmp_path: Path,
) -> None:
    env_file = tmp_path / "synthetic.env"
    env_file.write_text(
        'TAVILY_API_KEY="synthetic-tavily"\n'
        "export EXA_API_KEY='synthetic-exa'\n",
        encoding="utf-8",
    )
    assert benchmark.load_keys(env_file) == {
        "tavily": "synthetic-tavily",
        "exa": "synthetic-exa",
    }


def test_report_distinguishes_rates_and_estimates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output = []
    monkeypatch.setattr(
        benchmark, "write_private", lambda path, text: output.append(text)
    )
    state = {
        "sessions": {
            "tavily:stripe.com": {
                "company": "Stripe",
                "provider": "tavily",
                "domain": "stripe.com",
                "searches": [
                    {
                        "status": "completed",
                        "results": [
                            {
                                "url": "https://stripe.com/about",
                                "snippet_length": 100,
                            },
                            {
                                "url": "https://example.org/article",
                                "snippet_length": 200,
                            },
                        ],
                    }
                ],
                "extraction": {
                    "status": "completed",
                    "results": [{"success": True, "text_length": 1200}],
                },
            }
        }
    }
    benchmark.write_report(state)
    assert "tavily official-domain hits: 1/1" in output[0]
    assert (
        "| Stripe | tavily | yes | 1/2 | 150 | 1200 | completed |" in output[0]
    )
    assert "estimates" in output[0]
    assert "2.00" in output[0]
    assert "0.0160" in output[0]


def test_extract_response_rejects_unapproved_urls() -> None:
    body = {
        "results": [{"url": "https://other.example/", "raw_content": "text"}]
    }
    with pytest.raises(benchmark.BenchmarkError, match="unapproved"):
        benchmark.extraction_lengths(
            "tavily", body, ["https://stripe.com/approved"]
        )


@pytest.mark.live_provider_benchmark
def test_live_company_provider_benchmark() -> None:
    """Search and retrieval still need separate interactive approvals."""
    benchmark.run_live_benchmark()


@pytest.mark.provider_benchmark_preview
def test_preview_company_provider_benchmark() -> None:
    """List proposed searches without credentials or network calls."""
    for company in benchmark.load_companies():
        print(f"{company['name']} ({company['domain']}):")
        for template in benchmark.TEMPLATES:
            print(f"  {template.format(company=company['name'])}")


def test_live_entry_cleans_lock_and_reports_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state: dict[str, Any] = {"sessions": {}}
    reports: list[dict[str, Any]] = []
    monkeypatch.setattr(benchmark, "ROOT", tmp_path)
    monkeypatch.setattr(benchmark, "load_companies", lambda: [])
    monkeypatch.setattr(benchmark, "load_keys", lambda: {})
    monkeypatch.setattr(benchmark, "load_state", lambda: state)
    monkeypatch.setattr(benchmark, "write_report", reports.append)

    def fail(*args: object) -> None:
        raise benchmark.BenchmarkError("synthetic failure")

    monkeypatch.setattr(benchmark, "run_benchmark", fail)
    with pytest.raises(benchmark.BenchmarkError, match="synthetic failure"):
        benchmark.run_live_benchmark()
    assert reports == [state]
    assert not (tmp_path / ".validate-providers.lock").exists()
