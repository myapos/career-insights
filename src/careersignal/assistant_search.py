"""Stages for a consented, read-only assistant job search."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import Annotated, Any, Literal, Protocol, cast

import httpx
from psycopg import Connection
from pydantic import BaseModel, ConfigDict, Field, field_validator

from careersignal import assistant_cache
from careersignal.llm_gateway import (
    EVIDENCE_FIELDS,
    CloudflareSettings,
    ListingEvaluation,
    OllamaSettings,
    OpenRouterSettings,
    ToolResult,
)
from careersignal.read_models import JobFilters
from careersignal.skill_evidence import SKILL_TERMS

TITLE_LIMIT = 200
TITLE_CANDIDATE_LIMIT = 2_000
_TITLE_BATCH_BYTES = 12_000
EVALUATION_LIMIT = 200
_EVALUATION_BATCH = 20
# Other providers are limited to titles until reviewed (ADR 0032).
_FULL_EVIDENCE_PROVIDERS = frozenset({"jobicy"})
_TRACKED_SKILLS = {label.casefold(): label for label in SKILL_TERMS}
Database = Connection[tuple[object, ...]]
Verdict = Literal["match", "no_match", "insufficient_evidence"]


class AssistantSearchFilters(BaseModel):
    """Validate the model's untrusted proposed tool arguments."""

    model_config = ConfigDict(extra="forbid", strict=True)
    query: str = Field(default="", max_length=120)
    role: str = Field(default="", max_length=120)
    skill: str = Field(default="", max_length=80)
    location: str = Field(default="", max_length=120)
    eligibility: str = Field(default="", max_length=120)
    work_policy: Literal["", "remote", "hybrid", "onsite"] = ""
    provider: Literal["", "jobicy", "remote-ok", "jooble-gr"] = ""
    semantic_intent: str = Field(default="", max_length=600)
    unsupported: list[Annotated[str, Field(max_length=120)]] = Field(
        default_factory=list, max_length=5
    )

    @field_validator(
        "query",
        "role",
        "skill",
        "location",
        "eligibility",
        "semantic_intent",
    )
    @classmethod
    def valid_filter(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Invalid filter")
        return value.strip()

    @field_validator("unsupported")
    @classmethod
    def valid_unsupported(cls, values: list[str]) -> list[str]:
        if any("\x00" in value for value in values):
            raise ValueError("Invalid filter")
        return [value.strip() for value in values if value.strip()]


class AssistantTitleSelection(BaseModel):
    """Validate untrusted model-selected indices for one title batch."""

    model_config = ConfigDict(extra="forbid", strict=True)
    selected: list[int] = Field(max_length=TITLE_LIMIT)


class ListingJudgment(BaseModel):
    """Validate one untrusted model judgment about a supplied listing."""

    model_config = ConfigDict(extra="forbid", strict=True)
    id: int
    verdict: Verdict
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    rationale: str = Field(min_length=1, max_length=300)
    evidence: list[str] = Field(max_length=len(EVIDENCE_FIELDS))

    @field_validator("rationale")
    @classmethod
    def valid_rationale(cls, value: str) -> str:
        if "\x00" in value or not value.strip():
            raise ValueError("Invalid rationale")
        return value.strip()


class ListingJudgments(BaseModel):
    """Validate the untrusted judgments for one listing batch."""

    model_config = ConfigDict(extra="forbid", strict=True)
    judgments: list[ListingJudgment] = Field(max_length=_EVALUATION_BATCH)


class ListingConsentRequired(Exception):
    """Semantic evaluation requires consent to share listing details."""


class TooManyListings(Exception):
    """The candidate set exceeds the semantic evaluation bound."""


class TitleConsentRequired(Exception):
    """A role search requires separate title-sharing consent."""


class CloudConsentRequired(Exception):
    """Assistant model decisions require explicit cloud consent."""


class InvalidModelResponse(Exception):
    """The model proposed invalid search filters or title selections."""


class TooManyTitles(Exception):
    """The candidate title set exceeds the supported search bound."""


class InvalidCandidateTitle(Exception):
    """A title cannot safely be sent for matching."""


class CandidateTitlesChanged(Exception):
    """The candidate titles or listings changed during matching."""


class Planner(Protocol):
    """Provider gateway needed by the search stages."""

    def __call__(
        self,
        settings: OpenRouterSettings,
        questions: list[str],
        /,
        *,
        client: httpx.Client,
        cloudflare_settings: CloudflareSettings | None = None,
        cloud_approved: bool = False,
        titles: list[str] | None = None,
        ollama_settings: OllamaSettings | None = None,
        evaluation: ListingEvaluation | None = None,
    ) -> ToolResult: ...


class JobEvidence(Protocol):
    def __call__(
        self, connection: Database, filters: JobFilters, /, *, limit: int
    ) -> list[dict[str, object]]: ...


class CandidateTitles(Protocol):
    def __call__(
        self, connection: Database, filters: JobFilters, /, *, limit: int
    ) -> list[str]: ...


class CurrentJobs(Protocol):
    def __call__(
        self,
        connection: Database,
        /,
        *,
        limit: int = 100,
        offset: int = 0,
        search: str = "",
        filters: JobFilters | None = None,
    ) -> list[dict[str, object]]: ...


@dataclass(frozen=True)
class SearchDependencies:
    """Explicit gateway and read-only persistence boundaries."""

    read_database: Callable[[], Iterator[Database]]
    candidate_titles: CandidateTitles
    count_jobs: Callable[[Database, JobFilters], int]
    current_jobs: CurrentJobs
    plan: Planner
    job_evidence: JobEvidence
    planned: Callable[[bool], None] = lambda _semantic: None
    progress: Callable[[str], None] = lambda _text: None


@dataclass(frozen=True)
class SearchContext:
    """Inputs shared by the model-backed search stages."""

    questions: list[str]
    cloud_approved: bool
    title_cloud_approved: bool
    settings: OpenRouterSettings
    cloudflare: CloudflareSettings
    client: httpx.Client
    ollama: OllamaSettings | None = None
    listing_sharing_approved: bool = False


@dataclass(frozen=True)
class FilterPlan:
    """Validated filter plan, including cache and model attribution."""

    filters: AssistantSearchFilters
    attribution: assistant_cache.PlanCacheEntry
    cached: bool


def interpret_filters(
    context: SearchContext, dependencies: SearchDependencies
) -> FilterPlan:
    """Obtain, validate, and cache the model's proposed filters."""
    if context.ollama is None and not context.cloud_approved:
        raise CloudConsentRequired
    key = assistant_cache.cache_key(
        context.questions,
        None,
        context.settings,
        context.cloudflare,
        context.ollama,
    )
    entry = assistant_cache.get(assistant_cache.plan_cache, key)
    cached = entry is not None
    if entry is None:
        plan = _plan(context, dependencies)
        filters = AssistantSearchFilters.model_validate_json(plan.arguments)
    else:
        filters = AssistantSearchFilters.model_validate_json(
            entry.filters_json
        )
    filters = _move_untracked_skill(filters)
    if (
        filters.role
        and context.ollama is None
        and not context.title_cloud_approved
    ):
        raise TitleConsentRequired
    if filters.semantic_intent and not context.listing_sharing_approved:
        raise ListingConsentRequired
    if entry is None:
        entry = assistant_cache.PlanCacheEntry(
            expires=assistant_cache.expires_at(),
            filters_json=filters.model_dump_json(),
            provider=plan.provider,
            model=plan.model,
            fallback_reason=plan.fallback_reason,
        )
        assistant_cache.put(assistant_cache.plan_cache, key, entry)
    return FilterPlan(filters, entry, cached)


def _move_untracked_skill(
    filters: AssistantSearchFilters,
) -> AssistantSearchFilters:
    """Keep a skill as a hard filter only if stored evidence can match it."""
    if not filters.skill:
        return filters
    tracked = _TRACKED_SKILLS.get(filters.skill.casefold())
    if tracked is not None:
        return filters.model_copy(update={"skill": tracked})
    intent = "\n".join(
        part
        for part in (
            filters.semantic_intent,
            f"Required skill: {filters.skill}",
        )
        if part
    )
    return AssistantSearchFilters.model_validate(
        {**filters.model_dump(), "skill": "", "semantic_intent": intent}
    )


def find_candidate_titles(
    filters: JobFilters, dependencies: SearchDependencies
) -> list[str]:
    """Read and validate the bounded candidate title set."""
    with contextmanager(dependencies.read_database)() as database:
        titles = dependencies.candidate_titles(
            database, filters, limit=TITLE_CANDIDATE_LIMIT + 1
        )
    if len(titles) > TITLE_CANDIDATE_LIMIT:
        raise TooManyTitles
    if any(not title or len(title) > 300 for title in titles):
        raise InvalidCandidateTitle
    return titles


def title_batches(titles: list[str]) -> Iterator[list[str]]:
    """Split titles into bounded, ordered batches."""
    batch: list[str] = []
    size = 0
    for title in titles:
        title_size = len(title.encode("utf-8"))
        if batch and (
            len(batch) == TITLE_LIMIT or size + title_size > _TITLE_BATCH_BYTES
        ):
            yield batch
            batch = []
            size = 0
        batch.append(title)
        size += title_size
    if batch:
        yield batch


def select_titles(
    titles: list[str],
    role: str,
    context: SearchContext,
    dependencies: SearchDependencies,
) -> tuple[list[str], list[dict[str, str | bool | None]]]:
    """Select titles for the role alone, so other intent cannot prune them."""
    if context.ollama is None and not context.cloud_approved:
        raise CloudConsentRequired
    if context.ollama is None and not context.title_cloud_approved:
        raise TitleConsentRequired
    selected_titles: list[str] = []
    models: list[dict[str, str | bool | None]] = []
    for batch in title_batches(titles):
        key = assistant_cache.cache_key(
            [role],
            batch,
            context.settings,
            context.cloudflare,
            context.ollama,
        )
        entry = assistant_cache.get(assistant_cache.title_cache, key)
        cached = entry is not None
        if entry is None:
            selection = _plan(
                replace(context, questions=[role]), dependencies, batch
            )
            indices = AssistantTitleSelection.model_validate_json(
                selection.arguments
            ).selected
            if len(set(indices)) != len(indices) or any(
                index < 0 or index >= len(batch) for index in indices
            ):
                raise ValueError("Invalid selected title indices")
            entry = assistant_cache.TitleCacheEntry(
                expires=assistant_cache.expires_at(),
                indices=tuple(indices),
                provider=selection.provider,
                model=selection.model,
                fallback_reason=selection.fallback_reason,
            )
            assistant_cache.put(assistant_cache.title_cache, key, entry)
        selected_titles.extend(batch[index] for index in entry.indices)
        models.append(
            {
                "provider": entry.provider,
                "model": entry.model,
                "fallback_reason": entry.fallback_reason,
                "cached": cached,
            }
        )
    return selected_titles, models


def _plan(
    context: SearchContext,
    dependencies: SearchDependencies,
    titles: list[str] | None = None,
    evaluation: ListingEvaluation | None = None,
) -> ToolResult:
    options: dict[str, Any] = {}
    if titles is not None:
        options["titles"] = titles
    if evaluation is not None:
        options["evaluation"] = evaluation
    if context.ollama is not None:
        options["ollama_settings"] = context.ollama
    return dependencies.plan(
        context.settings,
        context.questions,
        client=context.client,
        cloudflare_settings=context.cloudflare,
        cloud_approved=context.cloud_approved,
        **options,
    )


def _clean(value: object, limit: int) -> str:
    """Bound untrusted listing text to one printable line."""
    if not isinstance(value, str):
        return ""
    printable = "".join(c if c.isprintable() else " " for c in value)
    return " ".join(printable.split())[:limit]


def listing_evidence(
    job: dict[str, object], listing_id: int
) -> dict[str, object]:
    """Build the sanitized fields a model may see for one listing."""
    evidence: dict[str, object] = {"id": listing_id}
    fields: tuple[tuple[str, str, int], ...] = (("title", "title", 300),)
    full = job.get("display_provider_id") in _FULL_EVIDENCE_PROVIDERS
    if full:
        fields += (
            ("company", "company", 200),
            ("location", "location_text", 200),
            ("work_policy", "work_policy", 20),
            ("eligibility", "eligibility_text", 200),
            ("seniority", "seniority", 40),
            ("employment_type", "employment_type", 40),
        )
    for name, column, limit in fields:
        value = _clean(job.get(column), limit)
        if value and value.casefold() != "unknown":
            evidence[name] = value
    skills = job.get("description_skills")
    if full and isinstance(skills, list):
        labels = [label for item in skills if (label := _clean(item, 80))]
        if labels:
            evidence["skills"] = labels
    return evidence


def evaluate_listings(
    candidates: list[dict[str, object]],
    intent: str,
    context: SearchContext,
    dependencies: SearchDependencies,
) -> tuple[list[dict[str, object]], list[dict[str, str | None]]]:
    """Judge every candidate in bounded batches and validate each answer."""
    if context.ollama is None and not context.cloud_approved:
        raise CloudConsentRequired
    if not context.listing_sharing_approved:
        raise ListingConsentRequired
    judgments: list[dict[str, object]] = []
    models: list[dict[str, str | None]] = []
    for start in range(0, len(candidates), _EVALUATION_BATCH):
        batch = candidates[start : start + _EVALUATION_BATCH]
        listings = [
            listing_evidence(job, index) for index, job in enumerate(batch)
        ]
        result = _plan(
            context,
            dependencies,
            evaluation=ListingEvaluation(intent, listings),
        )
        proposed = ListingJudgments.model_validate_json(
            result.arguments
        ).judgments
        if sorted(item.id for item in proposed) != list(range(len(batch))):
            raise ValueError("Every listing must be judged exactly once")
        for item in sorted(proposed, key=lambda judgment: judgment.id):
            supplied = listings[item.id].keys() - {"id"}
            if len(set(item.evidence)) != len(item.evidence) or not set(
                item.evidence
            ).issubset(supplied):
                raise ValueError("Invalid evidence reference")
            if item.verdict != "insufficient_evidence" and not item.evidence:
                raise ValueError("A verdict requires evidence")
            judgments.append(
                {**item.model_dump(), "id": str(batch[item.id]["id"])}
            )
        models.append(
            {
                "provider": result.provider,
                "model": result.model,
                "fallback_reason": result.fallback_reason,
            }
        )
        for item in sorted(proposed, key=lambda judgment: judgment.id):
            job = batch[item.id]
            dependencies.progress(
                f"{job['title']} at {job['company']}: "
                f"{item.verdict.replace('_', ' ')} - {item.rationale}\n"
            )
    return judgments, models


def semantic_search(
    filters: JobFilters,
    intent: str,
    candidate_titles: list[str] | None,
    context: SearchContext,
    dependencies: SearchDependencies,
) -> tuple[int, list[dict[str, object]], dict[str, object]]:
    """Judge the hard-filtered candidates against the semantic intent."""

    def read_candidates() -> list[dict[str, object]]:
        with contextmanager(dependencies.read_database)() as database:
            return dependencies.job_evidence(
                database, filters, limit=EVALUATION_LIMIT + 1
            )

    candidates = read_candidates()
    if len(candidates) > EVALUATION_LIMIT:
        raise TooManyListings
    judgments, models = evaluate_listings(
        candidates, intent, context, dependencies
    )
    if candidate_titles is not None:
        # Title selection happened before these listings were read.
        current_titles = find_candidate_titles(
            replace(filters, selected_titles=None), dependencies
        )
        if current_titles != candidate_titles:
            raise CandidateTitlesChanged
    if read_candidates() != candidates:
        raise CandidateTitlesChanged

    by_id = {str(judgment["id"]): judgment for judgment in judgments}

    def ids(verdict: Verdict) -> list[str]:
        chosen = [j for j in judgments if j["verdict"] == verdict]
        chosen.sort(key=lambda j: -cast(float, j["confidence"]))
        return [str(j["id"]) for j in chosen]

    matched = ids("match")
    unknown = ids("insufficient_evidence")
    jobs_by_id = {str(job["id"]): job for job in candidates}
    shown = [
        {k: v for k, v in jobs_by_id[i].items() if k != "description_skills"}
        for i in (matched + unknown)[:10]
    ]
    status = (
        "matched"
        if matched
        else "insufficient_evidence"
        if unknown
        else "no_match"
        if candidates
        else "no_candidates"
    )
    return (
        len(jobs_by_id),
        shown,
        {
            "intent": intent,
            "status": status,
            "candidate_count": len(jobs_by_id),
            "match_count": len(matched),
            "no_match_count": len(by_id) - len(matched) - len(unknown),
            "insufficient_count": len(unknown),
            "selected_ids": matched,
            "judgments": judgments,
            "models": models,
        },
    )


def query_current_jobs(
    filters: JobFilters,
    selected_titles: list[str] | None,
    candidate_titles: list[str] | None,
    dependencies: SearchDependencies,
) -> tuple[int, list[dict[str, object]]]:
    """Recheck candidate titles, then count and fetch current jobs."""
    with contextmanager(dependencies.read_database)() as database:
        if candidate_titles is not None:
            current_titles = dependencies.candidate_titles(
                database, filters, limit=TITLE_CANDIDATE_LIMIT + 1
            )
            if current_titles != candidate_titles:
                raise CandidateTitlesChanged
        applied_filters = replace(filters, selected_titles=selected_titles)
        total = dependencies.count_jobs(database, applied_filters)
        jobs = dependencies.current_jobs(
            database, limit=10, filters=applied_filters
        )
    return total, jobs


def search_jobs(
    context: SearchContext, dependencies: SearchDependencies
) -> dict[str, object]:
    """Run the search stages in order and return the API result."""
    try:
        dependencies.progress("Interpreting your search...\n")
        plan = interpret_filters(context, dependencies)
        filters = plan.filters
        dependencies.planned(bool(filters.semantic_intent))
        dependencies.progress("Search interpreted. Finding stored jobs...\n")
        job_filters = JobFilters(
            company_query=filters.query,
            skill=filters.skill,
            location=filters.location,
            eligibility=filters.eligibility,
            work_policy=filters.work_policy,
            provider=filters.provider,
        )
        titles: list[str] | None = None
        selected_titles: list[str] | None = None
        role_matching: dict[str, object] | None = None
        if filters.role:
            dependencies.progress("Matching candidate job titles...\n")
            titles = find_candidate_titles(job_filters, dependencies)
            selected_titles, models = select_titles(
                titles, filters.role, context, dependencies
            )
            role_matching = {
                "candidate_count": len(titles),
                "selected_titles": selected_titles,
                "models": models,
            }
        semantic_evaluation: dict[str, object] | None = None
        if filters.semantic_intent:
            dependencies.progress("Evaluating listing evidence...\n")
            total, jobs, semantic_evaluation = semantic_search(
                replace(job_filters, selected_titles=selected_titles),
                filters.semantic_intent,
                titles,
                context,
                dependencies,
            )
        else:
            total, jobs = query_current_jobs(
                job_filters, selected_titles, titles, dependencies
            )
        dependencies.progress("Search validated. Preparing results...\n")
    except ValueError as error:
        raise InvalidModelResponse from error
    return {
        "filters": filters.model_dump(),
        "role_matching": role_matching,
        "semantic_evaluation": semantic_evaluation,
        "jobs": jobs,
        "total": total,
        "provider": plan.attribution.provider,
        "model": plan.attribution.model,
        "fallback_reason": plan.attribution.fallback_reason,
        "planning_cached": plan.cached,
    }
