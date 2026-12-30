"""Verify the company-answer adapter uses the approved gateway policy."""

import json

import httpx
import pytest

from careersignal.company_research import (
    ProviderUnavailable,
    RetrievedEvidence,
)
from careersignal.company_research_generation import (
    CompanyResearchGenerationAdapter,
)
from careersignal.llm_gateway import (
    CLOUDFLARE_MODEL,
    CloudflareSettings,
    OpenRouterSettings,
)

EVIDENCE = (
    RetrievedEvidence(
        source_id="source-1",
        title="Fictional company",
        url="https://example.test/company",
        provider="tavily",
        retrieved_at="2026-12-26",
        excerpt="The company builds reporting tools.",
    ),
)


def _generator(client: httpx.Client) -> CompanyResearchGenerationAdapter:
    return CompanyResearchGenerationAdapter(
        OpenRouterSettings(
            "openrouter-test-key",
            "",
            cloud_enabled=True,
        ),
        client=client,
        cloudflare_settings=CloudflareSettings(
            "test-account",
            "cloudflare-test-token",
            free_plan_confirmed=True,
        ),
    )


def test_ollama_answer_draft_and_edit_use_only_local_server() -> None:
    payloads: list[dict[str, object]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "ollama.test"
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "fixture"}]})
        assert request.url.path == "/api/chat"
        body = json.loads(request.content)
        payload = json.loads(body["messages"][1]["content"])
        payloads.append(payload)
        text = (
            "The company builds tools [Source 1]."
            if "question" in payload
            else "Dear Fictional Labs, I use Python."
        )
        return httpx.Response(
            200, json={"model": "fixture", "message": {"content": text}}
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        generator = CompanyResearchGenerationAdapter(
            OpenRouterSettings("cloud-key", "", cloud_enabled=True),
            client=client,
            cloudflare_settings=CloudflareSettings("account", "token", True),
            ollama_environ={
                "CAREERSIGNAL_OLLAMA_BASE_URL": "http://ollama.test"
            },
        )
        with pytest.raises(ProviderUnavailable, match="approval"):
            generator.answer(
                "Question",
                EVIDENCE,
                cloud_approved=False,
                provider="ollama",
                model="fixture",
            )
        answer = generator.answer(
            "Question",
            EVIDENCE,
            cloud_approved=True,
            provider="ollama",
            model="fixture",
        )
        draft = generator.draft(
            "Engineer",
            "Fictional Labs",
            EVIDENCE,
            {"skills": ["Python"]},
            provider="ollama",
            model="fixture",
        )
        edited = generator.draft(
            "Engineer",
            "Fictional Labs",
            EVIDENCE,
            {"skills": ["Python"]},
            instruction="Shorten",
            current_text=draft.text,
            provider="ollama",
            model="fixture",
        )
    assert answer.provider == draft.provider == edited.provider == "ollama"
    assert answer.model == "fixture"
    assert "reviewed_profile" not in payloads[0]
    assert payloads[1]["reviewed_profile"] == {"skills": ["Python"]}
    assert payloads[2]["current_text"] == draft.text
    assert payloads[2]["edit_instruction"] == "Shorten"


@pytest.mark.parametrize("failure", ["timeout", "malformed", "bad_model"])
def test_ollama_generation_failure_does_not_fallback(failure: str) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "ollama.test"
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "fixture"}]})
        if failure == "timeout":
            raise httpx.ReadTimeout("secret", request=request)
        if failure == "malformed":
            return httpx.Response(200, text="secret")
        return httpx.Response(
            200, json={"model": "other", "message": {"content": "secret"}}
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        generator = CompanyResearchGenerationAdapter(
            OpenRouterSettings("cloud-key", "", cloud_enabled=True),
            client=client,
            cloudflare_settings=CloudflareSettings("account", "token", True),
            ollama_environ={
                "CAREERSIGNAL_OLLAMA_BASE_URL": "http://ollama.test"
            },
        )
        with pytest.raises(ProviderUnavailable) as error:
            generator.draft(
                "Engineer",
                "Fictional Labs",
                EVIDENCE,
                {"skills": ["Python"]},
                provider="ollama",
                model="fixture",
            )
    assert "secret" not in str(error.value)


def test_company_answer_uses_cloudflare_and_validates_citations() -> None:
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.url.host == "api.cloudflare.com"
        body = json.loads(request.content)
        assert body["model"] == CLOUDFLARE_MODEL
        assert (
            body["messages"][1]["content"].find(
                "The company builds reporting tools."
            )
            >= 0
        )
        return httpx.Response(
            200,
            json={
                "model": CLOUDFLARE_MODEL,
                "choices": [
                    {
                        "message": {
                            "content": "It builds reporting tools [Source 1]."
                        }
                    }
                ],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        answer = _generator(client).answer(
            "What does this company do?",
            EVIDENCE,
            cloud_approved=True,
        )

    assert answer.provider == "cloudflare_workers_ai"
    assert answer.model == CLOUDFLARE_MODEL
    assert answer.text.endswith("[Source 1].")
    assert len(requests) == 1


def test_draft_sends_profile_and_evidence_to_configured_gateway() -> None:
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.url.host == "api.cloudflare.com"
        body = json.loads(request.content)
        payload = json.loads(body["messages"][1]["content"])
        assert payload["reviewed_profile"] == {
            "skills": ["Python"],
            "experience": "Built reporting systems",
        }
        assert payload["sources"][0]["excerpt"] == (
            "The company builds reporting tools."
        )
        system_prompt = body["messages"][0]["content"]
        assert "natural, human, formal tone" in system_prompt
        assert "Do not include" in system_prompt
        assert "Source labels" in system_prompt
        return httpx.Response(
            200,
            json={
                "model": CLOUDFLARE_MODEL,
                "choices": [
                    {
                        "message": {
                            "content": (
                                "Dear Fictional Labs, my Python experience "
                                "matches your reporting work [Source 1]."
                            )
                        }
                    }
                ],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        draft = _generator(client).draft(
            "Python Engineer",
            "Fictional Labs",
            EVIDENCE,
            {
                "skills": ["Python"],
                "experience": "Built reporting systems",
            },
        )

    assert draft.provider == "cloudflare_workers_ai"
    assert draft.model == CLOUDFLARE_MODEL
    assert draft.profile_fields == ("skills", "experience")
    assert draft.source_ids == ("source-1",)
    assert draft.text == (
        "Dear Fictional Labs, my Python experience matches your reporting "
        "work."
    )
    assert "[Source" not in draft.text
    assert len(requests) == 1


def test_generation_bounds_history_and_reports_only_included_sources() -> None:
    payloads: list[dict[str, object]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        payloads.append(json.loads(body["messages"][1]["content"]))
        return httpx.Response(
            200,
            json={
                "model": CLOUDFLARE_MODEL,
                "choices": [{"message": {"content": "Grounded [Source 1]."}}],
            },
        )

    evidence = (
        RetrievedEvidence(
            "one",
            "First",
            "https://example.test/one",
            "tavily",
            "2026-01-01",
            "x" * 12000,
        ),
        RetrievedEvidence(
            "two",
            "Second",
            "https://example.test/two",
            "tavily",
            "2026-01-01",
            "omitted",
        ),
    )
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        generator = _generator(client)
        generator.answer(
            "Follow-up",
            evidence,
            cloud_approved=True,
            history=tuple(
                {"question": str(i), "answer": "y" * 4000} for i in range(7)
            ),
        )
        draft = generator.draft(
            "Engineer", "Fictional", evidence, {"skills": ["Python"]}
        )
    conversation = payloads[0]["conversation"]
    assert isinstance(conversation, list)
    assert len(conversation) == 5
    assert conversation[0]["question"] == "2"
    assert len(conversation[0]["answer"]) == 3000
    assert draft.source_ids == ("one",)


def test_draft_accepts_edit_instruction_and_current_text() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        payload = json.loads(body["messages"][1]["content"])
        assert payload["edit_instruction"] == (
            "Make the first paragraph shorter."
        )
        assert payload["current_text"].startswith("Dear Fictional Labs")
        system_prompt = body["messages"][0]["content"]
        assert "preserving its factual claims" in system_prompt
        assert "Make the requested edit measurable" in system_prompt
        return httpx.Response(
            200,
            json={
                "model": CLOUDFLARE_MODEL,
                "choices": [
                    {
                        "message": {
                            "content": (
                                "Dear Fictional Labs, I am interested in the "
                                "Python Engineer position."
                            )
                        }
                    }
                ],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        draft = _generator(client).draft(
            "Python Engineer",
            "Fictional Labs",
            EVIDENCE,
            {"skills": ["Python"]},
            instruction="Make the first paragraph shorter.",
            current_text=(
                "Dear Fictional Labs, I am interested in your Python "
                "Engineer role."
            ),
        )

    assert draft.text == (
        "Dear Fictional Labs, I am interested in the Python Engineer position."
    )


def test_company_answer_uses_openrouter_after_cloudflare_rate_limit() -> None:
    requests: list[str] = []
    model = "example/model:free"

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.host)
        if request.url.host == "api.cloudflare.com":
            return httpx.Response(429)
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": model,
                            "pricing": {
                                "prompt": "0",
                                "completion": "0",
                                "request": "0",
                            },
                        }
                    ]
                },
            )
        body = json.loads(request.content)
        assert body["model"] == "openrouter/free"
        assert body["provider"]["max_price"] == {
            "prompt": 0,
            "completion": 0,
            "request": 0,
        }
        return httpx.Response(
            200,
            json={
                "model": model,
                "choices": [
                    {"message": {"content": "It builds reporting tools."}}
                ],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        answer = _generator(client).answer(
            "What does this company do?",
            EVIDENCE,
            cloud_approved=True,
        )

    assert requests == [
        "api.cloudflare.com",
        "openrouter.ai",
        "openrouter.ai",
    ]
    assert answer.provider == "openrouter"
    assert answer.model == model


def test_company_answer_uses_openrouter_without_cloudflare() -> None:
    model = "example/model:free"
    requests: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.host)
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": model,
                            "pricing": {
                                "prompt": "0",
                                "completion": "0",
                            },
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "model": model,
                "choices": [{"message": {"content": "Answer [Source 1]."}}],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        generator = CompanyResearchGenerationAdapter(
            OpenRouterSettings("openrouter-test-key", "", cloud_enabled=True),
            client=client,
            cloudflare_settings=CloudflareSettings("", "", False),
        )
        answer = generator.answer(
            "Question",
            EVIDENCE,
            cloud_approved=True,
        )

    assert requests == ["openrouter.ai", "openrouter.ai"]
    assert answer.provider == "openrouter"
    assert answer.model == model


def test_company_answer_does_not_fallback_on_cloudflare_auth_error() -> None:
    requests: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.host)
        return httpx.Response(401, text="private provider details")

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(
            ProviderUnavailable,
            match="rejected the API token or permissions",
        ):
            _generator(client).answer(
                "What does this company do?",
                EVIDENCE,
                cloud_approved=True,
            )

    assert requests == ["api.cloudflare.com"]


def test_company_answer_requires_consent_and_valid_source_references() -> None:
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "model": CLOUDFLARE_MODEL,
                "choices": [{"message": {"content": "A fact [Source 2]."}}],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        generator = _generator(client)
        with pytest.raises(ProviderUnavailable, match="requires per-question"):
            generator.answer(
                "Question",
                EVIDENCE,
                cloud_approved=False,
            )
        with pytest.raises(
            ProviderUnavailable, match="invalid source reference"
        ):
            generator.answer(
                "Question",
                EVIDENCE,
                cloud_approved=True,
            )

    assert len(requests) == 1


def test_should_reject_streamed_answer_with_invalid_citations() -> None:
    from careersignal.llm_gateway import research_response_stream

    def handler(request: httpx.Request) -> httpx.Response:
        chunks = [
            {
                "model": CLOUDFLARE_MODEL,
                "choices": [
                    {
                        "delta": {"content": "Claim [Source 9]."},
                        "finish_reason": None,
                    }
                ],
            },
            {
                "model": CLOUDFLARE_MODEL,
                "choices": [{"delta": {}, "finish_reason": "stop"}],
            },
        ]
        return httpx.Response(
            200,
            text="".join(f"data: {json.dumps(item)}\n\n" for item in chunks),
        )

    provisional: list[str] = []
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with (
            research_response_stream(provisional.append),
            pytest.raises(
                ProviderUnavailable, match="invalid source reference"
            ),
        ):
            _generator(client).answer(
                "Question", EVIDENCE, cloud_approved=True
            )
    assert provisional == ["Claim [Source 9]."]
