# Backend module refactoring backlog

This list records implementation follow-ups that improve maintainability.
It does not authorize provider, database, API, or workflow behavior changes.
Refactors should preserve contracts, add tests before moving logic, and keep
provider, application, and persistence boundaries separate.

## Priority 1 — API and feature composition

1. **Continue splitting `api.py` into feature routers.**
   [api.py](../src/careersignal/api.py) is about 1,200 lines and still contains
   authentication, candidate profile/CV, assistant, jobs, market, and refresh
   handlers.
   - Extract authentication/session routes into an auth router.
   - Extract candidate profile/CV routes into candidate routers.
   - Extract assistant routes into an assistant router.
   - Extract jobs, market, provider, and refresh routes into feature routers.
   - Keep `api.py` as app assembly: middleware, lifespan, shared dependencies,
     router inclusion, and health-level composition.
   - Preserve route paths, request/response models, CSRF, origin checks,
     idempotency, error mapping, and dependency overrides used by tests.

2. **Review the company research router factory.**
   [company_research_api.py](../src/careersignal/company_research_api.py) owns
   HTTP concerns cleanly, but the factory currently uses several closures.
   - Prefer explicit, typed dependency objects or a small feature factory.
   - Reuse ordinary FastAPI dependencies where they do not create cycles.
   - Keep service orchestration outside HTTP handlers.

## Priority 2 — Read-side responsibility

3. **Split `read_models.py`.**
   [read_models.py](../src/careersignal/read_models.py) combines filters,
   canonical job reads, career matching, market analytics, provider history,
   and job details.
   - Separate job browsing/detail read models.
   - Separate market breakdown/salary/skill relationship queries.
   - Separate candidate matching/career guidance read models.
   - Separate ingestion-run and provider-history reads.
   - Keep shared SQL helpers and filter types typed and reusable.
   - Preserve the 24-hour/provider observation and canonical distinct-job rules.

4. **Split repository modules that combine several aggregates.**
   [dedup_repository.py](../src/careersignal/dedup_repository.py) is large and
   owns several stages of duplicate evidence and canonical merge persistence.
   Divide it by candidate lookup, evidence writes, decision storage, and
   canonical merge operations only where transaction boundaries remain clear.

## Priority 3 — LLM and workflow boundaries

5. **Split LLM gateway provider and capability concerns.**
   [llm_gateway.py](../src/careersignal/llm_gateway.py) mixes provider settings,
   HTTP transport, pricing checks, tool schemas, response parsing, routing,
   Cloudflare/OpenRouter policies, and generation.
   - Separate shared settings/result types.
   - Separate Cloudflare and OpenRouter adapters.
   - Separate search tool contracts and parsers.
   - Keep capability policy and redacted logging centrally testable.
   - Preserve free-model, consent, fallback, and pricing restrictions.

6. **Split assistant search stages.**
   [assistant_search.py](../src/careersignal/assistant_search.py) contains
   interpretation, title selection, candidate retrieval, cache coordination,
   and search orchestration.
   - Keep stages callable independently.
   - Move cache coordination behind named helpers if it grows further.
   - Preserve deterministic SQL application and no-keyword-post-processing rules.

7. **Split company research workflow state.**
   [company_research.py](../src/careersignal/company_research.py) combines state,
   graph nodes, in-memory checkpoint ownership, ports, fake/provider fallbacks,
   retry, expiry, and public state mapping.
   - Separate typed state and evidence contracts.
   - Separate graph construction from run-session ownership.
   - Separate search/retrieval/generation adapters.
   - Preserve exact approval binding, scope isolation, and checkpoint deletion.

## Lower priority

8. **Split other large modules only after a concrete ownership boundary is
   demonstrated.** Candidates include provider sync and skill-scenario
   modules. Avoid file splitting that only changes names without reducing
   coupling or responsibilities.

## Refactor acceptance rules

For each item:

- Add or retain focused tests before moving behavior.
- Preserve public HTTP/CLI contracts and typed boundaries.
- Keep provider payloads in adapters.
- Keep candidate data and source evidence on their existing privacy boundaries.
- Avoid migrations unless the move also changes persistence behavior.
- Run the smallest relevant suite, then the full backend suite.
- Record every completed split in `docs/STATUS.md` with test evidence.
