"""Session and framing checks for the research execution stream."""

import asyncio
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException, Request
from fastapi.routing import APIRoute

from careersignal.company_research import CompanyResearchService
from careersignal.company_research_api import create_company_research_router


def test_should_authorize_and_sanitize_research_progress_stream() -> None:
    service = CompanyResearchService()
    run = service.create(
        scope="browser-1", job_id=uuid4(), job_title="Engineer", company="Lab"
    )
    run_id = UUID(str(run["run_id"]))
    dependency = MagicMock()
    router = create_company_research_router(
        service_getter=lambda: service,
        read_database=dependency,
        authenticated_read_database=dependency,
        configured_google_auth_getter=dependency,
        job_lookup_getter=dependency,
        profile_lookup_getter=dependency,
    )
    endpoint = next(
        route.endpoint
        for route in router.routes
        if isinstance(route, APIRoute)
        and route.path.endswith("/observations/stream")
    )
    request = MagicMock(spec=Request)
    request.headers = {"origin": "http://127.0.0.1:5173"}
    request.session = {
        "company_research_scope": "browser-1",
        "csrf_token": "key",
    }
    request.is_disconnected = AsyncMock(return_value=False)

    async def exercise() -> None:
        with pytest.raises(HTTPException) as csrf_error:
            await endpoint(run_id, request, "wrong")
        assert csrf_error.value.status_code == 403
        request.session["company_research_scope"] = "other"
        with pytest.raises(HTTPException) as scope_error:
            await endpoint(run_id, request, "key")
        assert scope_error.value.status_code == 404
        request.session["company_research_scope"] = "browser-1"
        response = await endpoint(run_id, request, "key")
        assert response.media_type == "text/event-stream"
        iterator = cast(Any, response.body_iterator)
        frame = await anext(iterator)
        assert frame.startswith("event: observations\ndata: ")
        assert "initialize" in frame
        assert "Lab" not in frame
        service.cancel(scope="browser-1", run_id=run_id)
        assert await anext(iterator) == "event: closed\ndata: {}\n\n"
        await iterator.aclose()

    asyncio.run(exercise())


@pytest.mark.parametrize("fail", [False, True], ids=["success", "failure"])
@pytest.mark.parametrize("action", ["chat", "draft"])
def test_should_stream_provisional_text_then_result_or_safe_error(
    monkeypatch: pytest.MonkeyPatch,
    fail: bool,
    action: str,
) -> None:
    from careersignal import company_research_api
    from careersignal.company_research_api import (
        CompanyResearchChatRequest,
        CompanyResearchDraftRequest,
    )
    from careersignal.llm_gateway import _stream_callback

    service = CompanyResearchService()
    run = service.create(
        scope="browser-1", job_id=uuid4(), job_title="Engineer", company="Lab"
    )
    run_id = UUID(str(run["run_id"]))

    def generate(**kwargs: object) -> dict[str, object]:
        callback = _stream_callback.get()
        assert callback is not None
        callback("provisional")
        if fail:
            raise ValueError("private provider detail")
        return {"status": "ready", "conversation": []}

    monkeypatch.setattr(service, "generate_once", generate)

    async def run_inline(function: Any) -> None:
        function()

    monkeypatch.setattr(asyncio, "to_thread", run_inline)
    monkeypatch.setattr(
        company_research_api, "session_account_id", lambda *_args: uuid4()
    )
    dependency = MagicMock()
    router = create_company_research_router(
        service_getter=lambda: service,
        read_database=dependency,
        authenticated_read_database=dependency,
        configured_google_auth_getter=dependency,
        job_lookup_getter=dependency,
        profile_lookup_getter=lambda: lambda *_args: {"skills": ["Python"]},
    )
    endpoint = next(
        route.endpoint
        for route in router.routes
        if isinstance(route, APIRoute)
        and route.path.endswith(f"/{action}/stream")
    )
    request = MagicMock(spec=Request)
    request.headers = {"origin": "http://127.0.0.1:5173"}
    request.session = {
        "company_research_scope": "browser-1",
        "csrf_token": "key",
    }

    async def exercise() -> None:
        if action == "chat":
            payload = CompanyResearchChatRequest(
                question="What does it do?", provider_approved=True
            )
            response = await endpoint(run_id, payload, request, uuid4(), "key")
        else:
            draft_payload = CompanyResearchDraftRequest(
                source_ids=[],
                profile_fields=["skills"],
                provider_approved=True,
            )
            with pytest.raises(HTTPException) as csrf_error:
                endpoint(
                    run_id,
                    draft_payload,
                    request,
                    dependency,
                    uuid4(),
                    "wrong",
                )
            assert csrf_error.value.status_code == 403
            request.session["company_research_scope"] = "other"
            with pytest.raises(HTTPException) as scope_error:
                endpoint(
                    run_id,
                    draft_payload,
                    request,
                    dependency,
                    uuid4(),
                    "key",
                )
            assert scope_error.value.status_code == 404
            request.session["company_research_scope"] = "browser-1"
            response = endpoint(
                run_id, draft_payload, request, dependency, uuid4(), "key"
            )
        iterator = cast(Any, response.body_iterator)
        assert await asyncio.wait_for(anext(iterator), 3) == (
            'event: delta\ndata: "provisional"\n\n'
        )
        frame = await asyncio.wait_for(anext(iterator), 3)
        if fail:
            assert frame.startswith("event: error\ndata: ")
            assert "private provider detail" not in frame
        else:
            assert frame.startswith("event: complete\ndata: ")
            assert '"status": "ready"' in frame
        with pytest.raises(StopAsyncIteration):
            await anext(iterator)

    asyncio.run(exercise())
