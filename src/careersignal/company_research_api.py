"""HTTP handlers for bounded company research runs."""

import asyncio
import json
import logging
import os
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import contextmanager
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from psycopg import Connection
from pydantic import BaseModel, ConfigDict, Field, model_validator

from careersignal.ai_observability import (
    authenticated_trace,
    local_langfuse_settings,
)
from careersignal.candidate_auth import (
    GoogleAuthSettings,
    require_csrf,
    session_account_id,
)
from careersignal.candidate_profile_repository import account_exists
from careersignal.company_research import (
    ApprovalRejected,
    CompanyResearchError,
    CompanyResearchService,
    RunNotFound,
)
from careersignal.llm_gateway import (
    CLOUDFLARE_MODEL,
    CloudflareSettings,
    research_response_stream,
)
from careersignal.response_stream import response_stream

Database = Connection[tuple[object, ...]]
logger = logging.getLogger(__name__)


def trace_session_eligible(
    request: Request,
    settings_getter: Callable[[], GoogleAuthSettings | None],
    read_database: Callable[[], Iterator[Database]],
) -> bool:
    """Fail closed for tracing when a session's local account is missing."""
    if local_langfuse_settings(os.environ) is None:
        return False
    try:
        account_id = session_account_id(request, settings_getter())
        if account_id is None:
            return False
        with contextmanager(read_database)() as connection:
            return account_exists(connection, account_id)
    except Exception:
        logger.warning("langfuse_trace_eligibility_failed")
        return False


def company_research_scope(request: Request) -> str:
    """Bind in-memory runs to the signed browser session."""
    scope = request.session.get("company_research_scope")
    if not isinstance(scope, str):
        scope = str(uuid4())
        request.session["company_research_scope"] = scope
    return scope


def require_company_research_origin(request: Request) -> None:
    """Allow company research only from the configured local UI."""
    origin = request.headers.get("origin", "")
    allowed_origin = os.getenv(
        "CAREERSIGNAL_WEB_ORIGIN", "http://127.0.0.1:5173"
    ).rstrip("/")
    if origin.rstrip("/") != allowed_origin:
        raise HTTPException(403, "Company research requires the local UI")


class CompanyResearchCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_id: UUID
    query: str | None = Field(default=None, max_length=300)


class CompanyResearchSearchApproval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    search_hash: str = Field(min_length=64, max_length=64)
    search_approval_version: int = Field(ge=1, le=2**31 - 1)


class CompanyResearchSourceApproval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_ids: list[str] = Field(min_length=1, max_length=20)
    source_approval_version: int = Field(ge=1, le=2**31 - 1)


class GenerationApproval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider_approved: Literal[True]
    provider: Literal["cloud", "ollama"] = "cloud"
    model: str = Field(default="", max_length=200)

    @model_validator(mode="after")
    def valid_selection(self) -> "GenerationApproval":
        if self.provider == "ollama" and (
            not self.model.strip() or "\x00" in self.model
        ):
            raise ValueError("Select an Ollama model")
        return self


class CompanyResearchChatRequest(GenerationApproval):
    question: str = Field(min_length=1, max_length=500)


class CompanyResearchDraftRequest(GenerationApproval):
    source_ids: list[str] = Field(min_length=0, max_length=20)
    instruction: str | None = Field(default=None, min_length=1, max_length=500)
    current_text: str | None = Field(
        default=None, min_length=1, max_length=12000
    )
    profile_fields: list[
        Literal[
            "skills",
            "experience",
            "experience_years",
            "seniority",
            "domain",
            "goals",
            "location",
            "work_policy",
            "employment_type",
        ]
    ] = Field(min_length=1, max_length=9)


def create_company_research_router(
    *,
    service_getter: Callable[[], CompanyResearchService],
    read_database: Callable[[], Iterator[Database]],
    authenticated_read_database: Callable[
        [Request],
        Iterator[Database],
    ],
    configured_google_auth_getter: Callable[
        [],
        GoogleAuthSettings | None,
    ],
    job_lookup_getter: Callable[
        [],
        Callable[
            [Database, UUID],
            object | None,
        ],
    ],
    profile_lookup_getter: Callable[
        [],
        Callable[
            [Database, UUID],
            dict[str, object] | None,
        ],
    ],
) -> APIRouter:
    router = APIRouter(prefix="/api/v1/company-research")
    ReadDatabase = Annotated[Database, Depends(read_database)]
    CandidateReadDatabase = Annotated[
        Database,
        Depends(authenticated_read_database),
    ]

    @router.post("/runs")
    def create_run(
        payload: CompanyResearchCreateRequest,
        request: Request,
        database: ReadDatabase,
        x_csrf_token: Annotated[
            str | None,
            Header(alias="X-CSRF-Token"),
        ] = None,
    ) -> dict[str, object]:
        require_company_research_origin(request)
        require_csrf(request, x_csrf_token)
        job = job_lookup_getter()(database, payload.job_id)
        if job is None:
            raise HTTPException(404, "The selected job is unavailable.")
        job_id = getattr(job, "id")
        title = getattr(job, "title")
        company = getattr(job, "company")
        if not isinstance(job_id, UUID):
            raise HTTPException(404, "The selected job is unavailable.")
        if not isinstance(title, str) or not isinstance(company, str):
            raise HTTPException(404, "The selected job is unavailable.")
        result = service_getter().create(
            scope=company_research_scope(request),
            job_id=job_id,
            job_title=title,
            company=company,
            query=payload.query,
        )
        cloudflare = CloudflareSettings(
            account_id=os.getenv("CLOUDFLARE_ACCOUNT_ID", "").strip(),
            api_token=os.getenv("CLOUDFLARE_API_TOKEN", "").strip(),
            free_plan_confirmed=os.getenv(
                "CAREERSIGNAL_CLOUDFLARE_FREE_PLAN_CONFIRMED", ""
            ).lower()
            == "true",
        )
        openrouter = bool(os.getenv("OPENROUTER_API_KEY", "").strip())
        model = (
            os.getenv("CAREERSIGNAL_OPENROUTER_MODEL", "").strip()
            or "openrouter/free (automatically selected free model)"
        )
        result["generation_routing"] = {
            "cloudflare_model": CLOUDFLARE_MODEL
            if cloudflare.enabled
            else None,
            "openrouter_model": model if openrouter else None,
        }
        return result

    @router.post("/runs/{run_id}/approve-search")
    def approve_search(
        run_id: UUID,
        payload: CompanyResearchSearchApproval,
        request: Request,
        x_csrf_token: Annotated[
            str | None,
            Header(alias="X-CSRF-Token"),
        ] = None,
    ) -> dict[str, object]:
        require_company_research_origin(request)
        require_csrf(request, x_csrf_token)
        try:
            return service_getter().approve_search(
                scope=company_research_scope(request),
                run_id=run_id,
                search_hash=payload.search_hash,
                search_approval_version=payload.search_approval_version,
            )
        except ApprovalRejected as error:
            raise HTTPException(409, str(error)) from None
        except RunNotFound as error:
            raise HTTPException(404, str(error)) from None
        except CompanyResearchError as error:
            raise HTTPException(503, str(error)) from None

    @router.post("/runs/{run_id}/approve-sources")
    def approve_sources(
        run_id: UUID,
        payload: CompanyResearchSourceApproval,
        request: Request,
        x_csrf_token: Annotated[
            str | None,
            Header(alias="X-CSRF-Token"),
        ] = None,
    ) -> dict[str, object]:
        require_company_research_origin(request)
        require_csrf(request, x_csrf_token)
        try:
            return service_getter().approve_sources(
                scope=company_research_scope(request),
                run_id=run_id,
                source_ids=payload.source_ids,
                source_approval_version=payload.source_approval_version,
            )
        except ApprovalRejected as error:
            raise HTTPException(409, str(error)) from None
        except RunNotFound as error:
            raise HTTPException(404, str(error)) from None
        except CompanyResearchError as error:
            raise HTTPException(503, str(error)) from None

    @router.post("/runs/{run_id}/retry")
    def retry(
        run_id: UUID,
        request: Request,
        x_csrf_token: Annotated[
            str | None,
            Header(alias="X-CSRF-Token"),
        ] = None,
    ) -> dict[str, object]:
        require_company_research_origin(request)
        require_csrf(request, x_csrf_token)
        try:
            return service_getter().retry(
                scope=company_research_scope(request),
                run_id=run_id,
            )
        except RunNotFound as error:
            raise HTTPException(404, str(error)) from None
        except CompanyResearchError as error:
            raise HTTPException(503, str(error)) from None

    def trace_generation(
        request: Request, operation: Callable[[], dict[str, object]]
    ) -> dict[str, object]:
        with authenticated_trace(
            trace_session_eligible(
                request, configured_google_auth_getter, read_database
            )
        ):
            return operation()

    @router.post("/runs/{run_id}/chat")
    def chat(
        run_id: UUID,
        payload: CompanyResearchChatRequest,
        request: Request,
        idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
        x_csrf_token: Annotated[
            str | None,
            Header(alias="X-CSRF-Token"),
        ] = None,
    ) -> dict[str, object]:
        require_company_research_origin(request)
        require_csrf(request, x_csrf_token)
        try:
            service = service_getter()
            scope = company_research_scope(request)
            return trace_generation(
                request,
                lambda: service.generate_once(
                    scope=scope,
                    run_id=run_id,
                    key=idempotency_key,
                    payload={"action": "chat", **payload.model_dump()},
                    operation=lambda: service.chat(
                        scope=scope,
                        run_id=run_id,
                        question=payload.question,
                        provider_approved=payload.provider_approved,
                        provider=payload.provider,
                        model=payload.model,
                    ),
                ),
            )
        except RunNotFound as error:
            raise HTTPException(404, str(error)) from None
        except ApprovalRejected as error:
            raise HTTPException(409, str(error)) from None
        except CompanyResearchError as error:
            raise HTTPException(503, str(error)) from None

    @router.post("/runs/{run_id}/chat/stream")
    async def stream_chat(
        run_id: UUID,
        payload: CompanyResearchChatRequest,
        request: Request,
        idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
        x_csrf_token: Annotated[
            str | None, Header(alias="X-CSRF-Token")
        ] = None,
    ) -> StreamingResponse:
        require_company_research_origin(request)
        require_csrf(request, x_csrf_token)
        service = service_getter()
        scope = company_research_scope(request)
        try:
            service.observation_snapshot(scope=scope, run_id=run_id)
        except RunNotFound as error:
            raise HTTPException(404, str(error)) from None
        trace_enabled = await asyncio.to_thread(
            lambda: trace_session_eligible(
                request,
                configured_google_auth_getter,
                read_database,
            )
        )
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[tuple[str, object]] = asyncio.Queue()
        active = True

        def publish(kind: str, data: object) -> None:
            if active:
                loop.call_soon_threadsafe(queue.put_nowait, (kind, data))

        def perform() -> None:
            try:
                with (
                    authenticated_trace(trace_enabled),
                    research_response_stream(
                        lambda text: publish("delta", text)
                    ),
                ):
                    result = service.generate_once(
                        scope=scope,
                        run_id=run_id,
                        key=idempotency_key,
                        payload={"action": "chat", **payload.model_dump()},
                        operation=lambda: service.chat(
                            scope=scope,
                            run_id=run_id,
                            question=payload.question,
                            provider_approved=payload.provider_approved,
                            provider=payload.provider,
                            model=payload.model,
                        ),
                    )
                publish("complete", result)
            except (RunNotFound, ApprovalRejected, CompanyResearchError):
                publish(
                    "error",
                    "The answer could not be completed. "
                    "Start a new run if the outcome is uncertain.",
                )
            except Exception:
                publish(
                    "error",
                    "The answer could not be completed. "
                    "Start a new run if the outcome is uncertain.",
                )

        async def frames() -> AsyncIterator[str]:
            nonlocal active
            task = asyncio.create_task(asyncio.to_thread(perform))

            def worker_done(completed: asyncio.Task[None]) -> None:
                if not completed.cancelled() and completed.exception():
                    queue.put_nowait(("error", "The answer stream failed."))

            task.add_done_callback(worker_done)
            try:
                while True:
                    kind, data = await queue.get()
                    encoded = json.dumps(data, ensure_ascii=True)
                    yield f"event: {kind}\ndata: {encoded}\n\n"
                    if kind in ("complete", "error"):
                        break
            finally:
                active = False
                # Preserve idempotency after disconnect.
                # Worker completion is observed by the callback above.

        return StreamingResponse(
            frames(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @router.post("/runs/{run_id}/draft")
    def draft(
        run_id: UUID,
        payload: CompanyResearchDraftRequest,
        request: Request,
        database: CandidateReadDatabase,
        idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
        x_csrf_token: Annotated[
            str | None,
            Header(alias="X-CSRF-Token"),
        ] = None,
    ) -> dict[str, object]:
        profile = prepare_draft(payload, request, database, x_csrf_token)
        return generate_draft(
            run_id, payload, request, idempotency_key, profile
        )

    @router.post("/runs/{run_id}/draft/stream")
    def stream_draft(
        run_id: UUID,
        payload: CompanyResearchDraftRequest,
        request: Request,
        database: CandidateReadDatabase,
        idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
        x_csrf_token: Annotated[
            str | None, Header(alias="X-CSRF-Token")
        ] = None,
    ) -> StreamingResponse:
        profile = prepare_draft(payload, request, database, x_csrf_token)
        scope = company_research_scope(request)
        try:
            service_getter().observation_snapshot(scope=scope, run_id=run_id)
        except RunNotFound as error:
            raise HTTPException(404, str(error)) from None

        def perform(publish: Callable[[str], None]) -> dict[str, object]:
            with research_response_stream(publish):
                return generate_draft(
                    run_id, payload, request, idempotency_key, profile
                )

        return response_stream(perform)

    def prepare_draft(
        payload: CompanyResearchDraftRequest,
        request: Request,
        database: Database,
        x_csrf_token: str | None,
    ) -> dict[str, object]:
        require_company_research_origin(request)
        require_csrf(request, x_csrf_token)
        account_id = session_account_id(
            request,
            configured_google_auth_getter(),
        )
        if account_id is None:
            raise HTTPException(
                401,
                "Sign in to approve a cover-letter preview.",
            )
        profile = profile_lookup_getter()(database, account_id)
        if profile is None:
            raise HTTPException(
                404,
                "No locally reviewed profile is available.",
            )
        selected_profile: dict[str, object] = {
            field: profile.get(field)
            for field in payload.profile_fields
            if field in profile
        }
        if not selected_profile:
            raise HTTPException(
                422,
                "Select at least one locally reviewed profile field.",
            )
        return selected_profile

    def generate_draft(
        run_id: UUID,
        payload: CompanyResearchDraftRequest,
        request: Request,
        idempotency_key: UUID,
        selected_profile: dict[str, object],
    ) -> dict[str, object]:
        try:
            service = service_getter()
            scope = company_research_scope(request)
            return trace_generation(
                request,
                lambda: service.generate_once(
                    scope=scope,
                    run_id=run_id,
                    key=idempotency_key,
                    payload={
                        "action": "draft",
                        **payload.model_dump(),
                        "profile": selected_profile,
                    },
                    operation=lambda: service.approve_draft(
                        scope=scope,
                        run_id=run_id,
                        profile=selected_profile,
                        provider_approved=payload.provider_approved,
                        source_ids=payload.source_ids,
                        instruction=payload.instruction,
                        current_text=payload.current_text,
                        provider=payload.provider,
                        model=payload.model,
                    ),
                ),
            )
        except ApprovalRejected as error:
            raise HTTPException(409, str(error)) from None
        except RunNotFound as error:
            raise HTTPException(404, str(error)) from None
        except CompanyResearchError as error:
            raise HTTPException(503, str(error)) from None

    @router.post("/runs/{run_id}/cancel")
    def cancel(
        run_id: UUID,
        request: Request,
        x_csrf_token: Annotated[
            str | None,
            Header(alias="X-CSRF-Token"),
        ] = None,
    ) -> dict[str, object]:
        require_company_research_origin(request)
        require_csrf(request, x_csrf_token)
        try:
            return service_getter().cancel(
                scope=company_research_scope(request),
                run_id=run_id,
            )
        except RunNotFound as error:
            raise HTTPException(404, str(error)) from None

    @router.get("/runs/{run_id}/observations")
    def observations(
        run_id: UUID,
        request: Request,
    ) -> dict[str, object]:
        require_company_research_origin(request)
        try:
            return {
                "observations": service_getter().observations(
                    scope=company_research_scope(request),
                    run_id=run_id,
                )
            }
        except RunNotFound as error:
            raise HTTPException(404, str(error)) from None

    @router.post("/runs/{run_id}/observations/stream")
    async def stream_observations(
        run_id: UUID,
        request: Request,
        x_csrf_token: Annotated[
            str | None, Header(alias="X-CSRF-Token")
        ] = None,
    ) -> StreamingResponse:
        require_company_research_origin(request)
        require_csrf(request, x_csrf_token)
        scope = company_research_scope(request)
        service = service_getter()
        try:
            service.observation_snapshot(scope=scope, run_id=run_id)
        except RunNotFound as error:
            raise HTTPException(404, str(error)) from None

        async def events() -> AsyncIterator[str]:
            previous = ""
            while not await request.is_disconnected():
                try:
                    snapshot = service.observation_snapshot(
                        scope=scope, run_id=run_id
                    )
                except RunNotFound:
                    yield "event: closed\ndata: {}\n\n"
                    return
                payload = json.dumps(snapshot, separators=(",", ":"))
                if payload != previous:
                    yield f"event: observations\ndata: {payload}\n\n"
                    previous = payload
                else:
                    yield ": keepalive\n\n"
                await asyncio.sleep(1)

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    return router
