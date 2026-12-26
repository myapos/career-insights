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
