# CareerInsights

CareerInsights is a local-first, open-source career and job-market intelligence platform. Its long-term goal is to combine multi-source job discovery, explainable candidate matching, market analytics, and approval-gated career workflows in a production-quality reference implementation.

**Under active development.** Market intelligence is complete; candidate profiles and matching are in progress.

## Quick start

The public product name is **CareerInsights**. For backward compatibility, the
internal Python package and CLI remain `careersignal` (for example,
`python -m careersignal`).

From the repository root, install Docker Compose, [uv](https://docs.astral.sh/uv/getting-started/installation/),
Python 3.12, and Node.js 22.12 or newer. For a new database, complete the
[local database setup](#local-database) first, including `.env`, migrations,
and application-role provisioning. Existing installations must keep using
their original Compose project and database credentials.

Third-party credentials are optional. To enable Jooble, the cloud assistant,
Google sign-in, or the company-research benchmark, follow the
[API and provider setup guide](docs/api-setup.md).

Install the Python and web dependencies once, or after their lockfiles change:

```sh
uv sync --locked --python 3.12 --extra dev
npm --prefix web ci
```

Start the database, API, and web development server concurrently:

```sh
./scripts/start-dev.sh
```

This uses Docker Compose's normal project selection. If your data is in a
different project, pass its name explicitly, for example:

```sh
./scripts/start-dev.sh careersignal-smoke
```

To also start an existing, separately configured local Langfuse deployment:

```sh
./scripts/start-dev.sh --langfuse careersignal-smoke
```

Langfuse is optional and its startup failure does not stop CareerSignal. The
launcher does not install Langfuse or enable tracing; see the
[Langfuse setup and lifecycle guide](docs/api-setup.md#local-langfuse-observability).

Ensure `CAREERSIGNAL_DATABASE_URL` in `.env` points to the selected project's
database. The launcher checks database readiness but does not migrate, seed,
provision roles, or directly start a provider sync. The API and web server may
briefly start before the database is ready. Stop existing API or web development
servers using ports 8000 or 5173 before running the launcher. Open
[Jobs](http://127.0.0.1:5173/),
[API docs](http://127.0.0.1:8000/docs), or
[Studio](http://127.0.0.1:55300/). Opening Jobs or Market triggers the
dashboard's first provider refresh for that API process; an enabled refresh
schedule can also start syncs.

Press Ctrl+C to stop the API and web server; Docker services keep running. To
stop those services too, run `docker compose stop` (or
`docker compose -p careersignal-smoke stop` for that example project).
Langfuse is a separate Compose project and must be stopped separately using
the [Langfuse instructions](docs/api-setup.md#local-langfuse-observability).
See [individual services](#starting-and-stopping-individual-services) to run
or stop each component separately.

### Starting and stopping individual services

Run these commands from the repository root, after completing the setup above.
The Docker examples use `careersignal-smoke` as a project name. If you use
another project, substitute its name; for the default Compose project, omit
`-p careersignal-smoke`. Keep the same project and database credentials when
returning to existing data.

**Database:**

```sh
docker compose -p careersignal-smoke up -d db
docker compose -p careersignal-smoke stop db
```

Stopping the database leaves its volume intact, but database-backed API
requests and Studio will not work until it is running again.

**Studio:**

```sh
docker compose -p careersignal-smoke up -d studio
docker compose -p careersignal-smoke stop studio
```

Starting Studio also starts its `meta` and `db` dependencies if needed.
Stopping Studio leaves those services running. To control the metadata service
separately, use `docker compose -p careersignal-smoke up -d meta` or
`docker compose -p careersignal-smoke stop meta`; Studio needs it to work.
Check container status with `docker compose -p careersignal-smoke ps`.

**API:** With the database running and `CAREERSIGNAL_DATABASE_URL` set in
`.env`, start the API in its own terminal:

```sh
uv run --env-file .env --no-sync uvicorn careersignal.api:app --host 127.0.0.1 --reload --reload-dir src
```

Press Ctrl+C in that terminal to stop it.

### Local Python debugging

The recommended workflow is VS Code's Python debugger. Install Microsoft's
**Python** and **Python Debugger** extensions, then select the workspace
interpreter at `.venv/bin/python` with **Python: Select Interpreter**.

Create `.vscode/launch.json` with:

```json
{
  "version": "0.2.0",
  "configurations": [
    {
      "name": "CareerInsights API",
      "type": "debugpy",
      "request": "launch",
      "module": "uvicorn",
      "cwd": "${workspaceFolder}",
      "args": [
        "careersignal.api:app",
        "--host",
        "127.0.0.1",
        "--port",
        "8000"
      ],
      "envFile": "${workspaceFolder}/.env",
      "justMyCode": true
    }
  ]
}
```

Start the database and web server in terminals:

```sh
docker compose -p careersignal-smoke up -d --wait db meta studio
npm --prefix web run dev -- --strictPort
```

Then select **CareerInsights API** under **Run and Debug** and press `F5`.
Click beside a line number in `src/careersignal/` to add a breakpoint, trigger
the action in the browser, and inspect values in the Variables panel or Debug
Console. For example, the Debug Console accepts `state`,
`payload.model_dump()`, and `result`.

Do not also run the API through `start-dev.sh`; VS Code is already using port
8000. The debug configuration intentionally omits Uvicorn `--reload` so
breakpoints remain stable.

As a terminal-only alternative, start the complete local stack with:

```sh
./scripts/start-dev.sh --debug-api
```

Add `breakpoint()` in the API or service code, trigger the action in the web
app, and use the API terminal to inspect values. Useful `pdb` commands include
`p`, `pp`, `where`, `up`, `down`, `n`, `s`, and `c`. The debug API does not use
`--reload`; source changes require restarting the launcher.

**Web:** With the API running, start the web server in another terminal:

```sh
npm --prefix web run dev
```

Press Ctrl+C in that terminal to stop it. When using the combined
`start-dev.sh` launcher instead, Ctrl+C stops both the API and web server,
while the Docker services continue running.

## Job search assistant

Configure [Ollama](docs/api-setup.md#ollama), Cloudflare Workers AI, or
OpenRouter in the ignored `.env`, then restart the API. Sign in and open
**Settings → AI provider** to save one provider and model for all assistants.
Ollama models must report both tool and text-generation support; Ollama never
falls back to cloud. Signed-out users use cloud; signing out keeps the saved
preference for your next sign-in, while deleting the profile removes it.
Open the **Job assistant**
in the bottom corner and approve
sending questions, job titles, and listing details to that server. Alternatively, select cloud
and check the cloud AI consent box to send each submitted question, up to
four previous questions, candidate stored job titles, and, for requests that
need judgment, candidate listing details (titles, companies, locations, work
details, and extracted skill labels) to configured cloud providers. These may
contain identifying information. CareerInsights may route a request to another
configured provider when needed; the provider and model used appear with the
results. Consent remains checked until you uncheck it or leave the page; it is
not saved. Do not enter CV content, contact details, or other personal
information. Conversation state is kept in the current page session and can be
cleared; the assistant does not read your candidate profile. Providers have
their own data policies. Press Enter to submit a search; use Shift+Enter to
insert a new line. Use the Up and Down arrows to browse previous questions;
Down returns to your unsent draft. In multiline text, history navigation starts
at the first or last line.

For company-research answers and cover-letter previews, independently approve
the data sent to the configured provider. Research source approvals remain separate, and
drafts require a signed-in, reviewed profile. See the
[Ollama setup guide](docs/api-setup.md#ollama).

The model first separates the question into two parts. **Structured filters**
are things you clearly asked for that stored listings record: company,
location, eligibility, work policy, source, a required tracked skill, and a
role. The database applies them exactly. Everything else is **semantic intent**:
your own wording, which is never turned into a filter. For example, "frontend
engineer jobs related with AI" retrieves frontend engineer candidates and asks
the model to judge AI relevance, whereas "frontend jobs requiring React" also
filters on the React skill. See
[ADR 0032](docs/adr/0032-assistant-semantic-intent.md).

For a role search, the API sends the role and candidate job titles in batches
to the selected model, validates the selected identifiers, and applies exact
selected-title filters locally.
Up to 2,000 distinct titles are processed, 200 per batch, one batch after
another; unusually long titles may require more batches. Broader role searches
return an error asking for narrower filters rather than an incomplete count.

For semantic intent, the model judges every listing that passed the structured
filters as a match, not a match, or **insufficient evidence**, with confidence,
a short reason, and the listing fields it used. Full descriptions are not
stored, so insufficient evidence is common and does not mean a listing fails
your request. Jobicy listings supply title, company, location, work details,
and extracted skill labels; Remote OK and Jooble listings supply the title
only. At most 200 listings are judged, in batches of 20; a broader request asks
you to narrow it. Judgments are shown separately from listing data and are not
stored or cached. Candidate profiles and CVs are not sent.

Validated filter plans
and title selections are cached separately in API process memory for up to
15 minutes. Filter plans require identical question context and provider
configuration; title selections require an identical role and title batch. The UI
marks cached interpretations and selections with their original attribution.
The API still checks consent and queries current job data on every search.
Restarting the API clears both caches; clearing the conversation does not.
Cache keys are keyed digests. Plan entries contain validated filters, which can
include text derived from questions; title entries contain identifiers and
attribution, not title text. Expired entries cannot be reused and are removed
on later cache activity. Larger batches can affect model accuracy and consume
more tokens per request.

### Chat input tips

On phones, use **Job assistant** beside the **Job market** heading or the
floating launcher. Both open the same conversation and preserve unsent text.

Job search, company research, and cover-letter instruction inputs include a
borderless **Chat input help** icon. It opens a modal summarizing shortcuts,
available icon actions, and practical tips for clear questions and edits.

Job details, sync details, and chat-help modals fade in and out, including
their backdrops. Animations are disabled when reduced motion is preferred.
The job-assistant panel uses the same fade timing; closing restores focus
after the fade and keeps the conversation available when reopened.

Press Enter to submit an enabled request, or Shift+Enter for a new line.
On the first line, Up recalls the latest history entry and then older entries.
On the last line, Down browses newer entries and eventually restores unsent
text. Arrow shortcuts require no selection or modifier keys. Keep requests
specific, refine them with follow-ups, and verify completed answers and drafts.

### Search order

The backend implementation is organized as named stages in
[`assistant_search.py`](src/careersignal/assistant_search.py); the API route
handles request checks and maps stage errors to HTTP responses.

1. **Check the request.** The API requires consent for the selected provider,
   a permitted origin, and a new idempotency key.
2. **Interpret the question.** The API reuses an eligible filter plan or asks
   the model to propose structured filters, a role, and semantic intent. The
   API validates the proposal. A proposed skill that is not tracked becomes
   semantic intent.
3. **Find and select titles, if needed.** For a role search with title consent,
   the API retrieves distinct candidate titles using the structured filters.
   For each batch it reuses a matching cached selection or asks the model to
   select IDs from that batch. The API validates the IDs. No candidate titles
   means no title-matching model call. Without a role, this step is skipped.
4. **Judge semantic intent, if any.** With listing-sharing consent, the model
   judges each hard-filtered candidate. The API validates IDs, confidence, and
   evidence references; malformed output fails the whole search.
5. **Query current jobs.** The API counts and fetches jobs with the structured
   filters and selected titles, and rechecks that the candidates have not
   changed. A change causes a retry error rather than a partial result.
6. **Return one response.** The frontend receives the filters, selected titles,
   judgments, model attribution, count, and up to ten listings. With semantic
   intent the count covers the structured filters; matched, not matched, and
   insufficient-evidence counts are reported separately.

The model decides what each part of a question means; there are no keyword
rules. For example:

| Question | Likely structured filters | Likely semantic intent |
|---|---|---|
| "Find React developer jobs in Sweden" | role, location or eligibility | none |
| "Show me frontend jobs requiring React" | role, skill | none |
| "Frontend engineer jobs related with AI" | role | relevance to AI |
| "Jobs at Acme with a calm on-call culture" | company | calm on-call culture |

These are illustrative, not guaranteed model outputs. Country wording may be
interpreted as listing location or applicant eligibility; check the displayed
filters.

### Cache example

Suppose the validated filters for "Find remote React developer jobs in Sweden"
produce this candidate batch, numbered within that batch:

| ID | Candidate title |
|---|---|
| 0 | Product Manager |
| 1 | React Developer |
| 2 | Senior Fullstack Engineer |

The model might select IDs 1 and 2. The title-selection cache remembers those
validated IDs and the model attribution for that exact role,
batch, and provider configuration. It does not cache the job listings or
count. The choice is illustrative: AI selections can include or omit relevant
titles.

- **First search:** Both caches miss. The API requests a filter plan and, for
  the candidate batch, a title selection; it then queries current jobs.
- **Repeat within 15 minutes:** With the exact same question context, provider
  configuration, and candidate batch, both caches can hit. No model call is
  needed for those stages, but the API still queries current jobs and counts.
- **A candidate title changes:** The filter-plan cache can still hit, while
  each changed title batch misses and is classified again. Unchanged batches
  can still hit.
- **Question history changes:** Even if the latest question looks identical,
  a different question context changes the filter-plan cache key; title
  selections are reused if the role and batch are unchanged. The UI sends up to five
  recent distinct questions; it also sends a new idempotency key per search.

Each cache entry expires 15 minutes after it is stored, and can be evicted
earlier when its bounded cache is full. Restarting the API clears both.

When multiple batches are needed, the API processes them one after another.
Each model response contains IDs for that batch only; the API validates those
IDs and appends the corresponding titles to one aggregate selected-title list.
After every batch succeeds, it applies that full list as an exact local filter,
counts and fetches the matching jobs, and returns one response to the frontend.
The response includes the combined selected titles and one provider/model/cache
attribution entry per batch. The frontend does not receive or display partial
batch results. If a batch fails, the search fails rather than returning a
partial count or listing set.

```mermaid
flowchart LR
    User[Free-form question] --> UI[Vue assistant]
    subgraph LocalAPI["Local API process"]
        API[API route]
        Search[Search stages]
        PlanCache[(Filter-plan cache<br/>15-minute TTL)]
        TitleCache[(Title-selection cache<br/>15-minute TTL)]
    end
    UI -->|Question context and consent| API
    API -->|Validated request| Search
    Search -->|Look up context and configuration| PlanCache
    PlanCache -->|Hit: validated filters and attribution| Search
    Search -.->|Store validated filter plan| PlanCache
    Search -->|Plan cache miss: question and filter schema| Gateway[LLM gateway]
    Gateway -->|Explicit selection| Ollama[Configured Ollama server]
    Ollama -->|Tool result or error; no cloud fallback| Gateway
    Gateway -->|Cloudflare when configured| CF[Cloudflare Workers AI]
    Gateway -->|If Cloudflare is not configured| OR[OpenRouter free model]
    CF -->|Tool result or error| Gateway
    Gateway -->|One backup for rate limit or missing tool call| OR
    OR -->|Tool result or error| Gateway
    Gateway -->|Tool arguments and provider/model| Search
    Search -->|Validated non-role filters| DB[(Local PostgreSQL)]
    DB -->|Candidate job titles| Search
    Search -->|Look up role, title batch and configuration| TitleCache
    TitleCache -->|Hit: validated IDs and attribution| Search
    Search -.->|Store validated title selection| TitleCache
    Search -->|Title cache miss: role and candidate titles| Gateway
    Gateway -->|Selected title IDs| Search
    Search -->|Structured and selected-title filters| DB
    DB -->|Matching jobs, evidence and count| Search
    Search -->|Semantic intent: questions and sanitized listings| Gateway
    Gateway -->|Listing judgments| Search
    Search -->|Search result| API
    API -->|Filters, results, judgments, provider and model| UI
```

For role intent, the model selects among candidate titles rather than relying on
literal title variants. The assistant shows the selected titles and models;
AI role matching may include or miss relevant titles. Structured filters,
including a required skill, apply to every selected title. Listing location is the location recorded for a job;
applicant eligibility is an exact provider-reported region. Those constraints
are independent, and broader regions or listings with unknown eligibility are
excluded when eligibility is selected. Requests search cannot evaluate at all,
such as performing actions or changing result order, are reported as
unsupported. Check the displayed filters, semantic intent, and any
unsupported criteria before interpreting the results.
CareerInsights applies them to locally stored listings and displays the total,
up to ten jobs, provider attribution, and original links. This does not refresh
job providers. Listings may be stale or incomplete. The assistant does not yet
answer general market questions or search the web.

The interpretation and title-selection evaluations use pytest to compare a
selected model with synthetic questions and fictional job titles. They
cover role families, locations, follow-ups, unsupported criteria, title variants,
and cases with no relevant titles. Normal `pytest` runs collect
but skip these cases. To run all backend tests including live model evaluation,
configure provider credentials in `.env` and run:

```sh
uv run --env-file .env --no-sync pytest --live-model-evaluation
```

The flag explicitly approves sending the synthetic cases to the selected
provider. To run only the evaluation and save a JUnit report:

```sh
mkdir -p evaluation-reports
uv run --env-file .env --no-sync pytest tests/test_assistant_interpretation_evaluation.py \
  tests/test_assistant_title_evaluation.py --live-model-evaluation \
  --junitxml=evaluation-reports/assistant.xml -o junit_family=legacy
```

Select a single provider with `--evaluation-provider=cloudflare`,
`--evaluation-provider=openrouter`, or `--evaluation-provider=ollama`.
For Ollama, set `CAREERSIGNAL_OLLAMA_BASE_URL` and
`CAREERSIGNAL_EVALUATION_OLLAMA_MODEL` to an installed, tool-capable model.
The default `cloud` preserves the normal Cloudflare-first fallback policy;
the explicit single-provider choices do not use that fallback. OpenRouter's
automatic model router may select different eligible models between calls, so
use a specific eligible free model for a controlled comparison.

The report includes each case's result, requested and actual provider, model,
elapsed request time, dataset fingerprint, Git revision, and whether the
working tree is clean, dirty, or unknown. Title cases also report precision and
recall and require an exact set match. To compare providers or models, configure
one at a time and save a separate report for each run. Compare the same clean
revision, identical cases and dataset fingerprints, and repeat runs; results can
vary. Latency includes network and gateway time and is not a
controlled benchmark. JUnit reports may include test failure details; keep them
local if they contain information you do not want to share.
When Cloudflare Workers AI is configured, it is the preferred provider for
assistant searches. Configure `CLOUDFLARE_ACCOUNT_ID`,
`CLOUDFLARE_API_TOKEN`, and
`CAREERSIGNAL_CLOUDFLARE_FREE_PLAN_CONFIRMED=true` in `.env`. Set the
confirmation only after verifying the account is on the standard Workers Free
plan with no billing method attached; it is an operator attestation, not an
account-plan check. The assistant uses
[`@cf/google/gemma-4-26b-a4b-it`](https://developers.cloudflare.com/workers-ai/models/gemma-4-26b-a4b-it/),
which Cloudflare lists as supporting function calling and zero data retention.
Cloudflare provides [10,000 Neurons per day on Workers Free](https://developers.cloudflare.com/workers-ai/platform/pricing/),
resetting at 00:00 UTC. The same cloud AI consent covers both providers and is
required for each search. OpenRouter is used as backup if Cloudflare returns
a rate-limit response or omits the required search tool call; other Cloudflare
errors are reported rather than hidden by another provider. If the OpenRouter
backup also fails, the API reports both failures without exposing provider
response bodies. Set `OPENROUTER_API_KEY` in `.env` to enable this backup.
Without a configured Cloudflare account, the assistant continues to use
OpenRouter as its provider. Its `openrouter/free` router selects a
tool-capable free model; the returned model is checked against the catalog for
zero pricing, and routing caps its price at zero. Set
`CAREERSIGNAL_OPENROUTER_MODEL` to pin an eligible `:free` model. In automatic
mode, a 404, recognized upstream model limit, or missing tool call may trigger
one additional catalog-verified free model when no retry delay is specified.
Provider, model, and any provider fallback are shown with the results.
Requests fail safely if neither configured provider can serve the search;
regular job search remains available. The API supports a dry run and requires
a unique idempotency key; duplicate keys are rejected in memory for 15
minutes within one API process. If a search fails because of a server/provider
error, network failure, or listings changing during matching, the assistant
keeps the question and offers an explicit **Retry search** action. It does not
retry automatically; each attempt has a fresh idempotency key. Client errors
such as invalid input or missing consent do not offer retry.

## Local CV import

On the private Linux installation, [configure Google sign-in](docs/google-sign-in.md).
Install Poppler for PDF support (`sudo apt install poppler-utils` on Ubuntu).
DOCX and ODT use the Python standard library. Keep sign-in disabled in the public demo.

1. Sign in and open **Candidate → Import skills from your CV**.
2. Choose a PDF, DOCX, or ODT up to 2 MiB with selectable text. For a test, use the [fictional DOCX](src/careersignal/fixtures/alex-demo.docx).
3. Review each excerpt, check the skills you use and choose **Add selected skills** or use **Add all skills** to include every suggestion. Existing entries stay in the draft.
4. Choose **Save profile** to persist your reviewed changes. Reload to verify them.

The local API processes the file in memory. Dismiss the preview to clear its excerpts.
Scans need manual entry. The parser suggests catalog skills only and leaves other fields for you to complete.

## Local database

Copy `.env.example` to `.env` and set separate values for `CAREERSIGNAL_DB_PASSWORD` and `CAREERSIGNAL_APP_DB_PASSWORD`. Generate the application password with `openssl rand -hex 24` so it can also be used in a connection URL. Then run:

```sh
docker compose up -d db meta studio
docker compose run --rm migrate
docker compose run --rm migrate -f /work/seed.sql
docker compose run --rm -T --entrypoint sh migrate /work/provision_app.sh
```

Open Studio at http://127.0.0.1:55300. PostgreSQL listens on localhost port 55432 by default. Studio and the migration service use the local `postgres` administrator. Set `CAREERSIGNAL_DATABASE_URL` and `CAREERSIGNAL_TEST_DATABASE_URL` to use the restricted `careersignal_app` role, for example `postgresql://careersignal_app:<app-password>@127.0.0.1:55432/postgres`. Use the value you configured in `.env`. Migrations and fictional seed data can be applied again to the same database. Stop the services with `docker compose down` to keep the database volume.

### Returning to an existing database

Closing the laptop may stop the containers; it does not by itself require a
migration or remove a Docker volume. From the repository root, start the **same
Compose project** as before. Compose project names select separate database
volumes, even when they use the same local ports. `docker compose ls --all`
and `docker volume ls` can help identify previous projects and volumes. For
example, use `docker compose -p careersignal-smoke up -d db meta studio` for
the `careersignal-smoke` project. Stop any other project using those ports
first; don't delete its volume. In Studio, select the `careersignal` schema to
view application tables.

If Studio appears empty or the API returns 503, check the selected project,
the database URL and credentials in `.env`, and readiness:

```sh
uv run --env-file .env --no-sync python -m careersignal db-health
```

`ready` confirms connectivity and the schema checks; `database_check_failed`
can indicate a connection or authentication problem. If the schema is
outdated, apply migrations to the selected project with
`docker compose -p PROJECT run --rm migrate` (omit `-p PROJECT` for the
default project). Run app-role provisioning for a newly initialized database
as shown above. Migrations and the fictional seed cannot restore previously
collected data from a deleted volume. Avoid `docker compose down -v` and
Docker volume pruning when preserving data.

## Python development

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and run these commands from the repository root. uv manages the local virtual environment using the checked-in lockfile.

```sh
uv sync --locked --python 3.12 --extra dev
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
uv run --no-sync mypy
uv run --no-sync pytest
```

To apply Ruff's safe automatic fixes and reformat Python files, run:

```sh
uv run --no-sync ruff check --fix . && uv run --no-sync ruff format .
```

Then run `uv run --no-sync ruff check .` again. Some findings, such as long string literals, may need a manual edit.

Set `CAREERSIGNAL_TEST_DATABASE_URL` to a connection URL for your seeded local PostgreSQL database to run the repository integration test. Without that setting, pytest skips the database test. CI supplies a disposable database.

Set `CAREERSIGNAL_DATABASE_URL` in your shell to check database readiness with `uv run --no-sync python -m careersignal db-health`. The command writes a JSON event to standard error and exits with a nonzero status when the database or initial migration is unavailable. The event excludes the connection URL.

With the current migrations applied, run `uv run --no-sync python -m careersignal ingest-fictional` to ingest two fictional observations. Pass the reported UUID back as `--run-id UUID` to retry the same run. A new run ID records a new observation of each listing.

### On-demand provider ingestion

Apply the current migrations and set `CAREERSIGNAL_DATABASE_URL` first. A Jobicy run with `--tag` previews the count for a keyword. Run without `--tag` to publish the baseline snapshot.

```sh
uv run --no-sync python -m careersignal ingest jobicy --tag fastapi
uv run --no-sync python -m careersignal ingest jobicy
uv run --no-sync python -m careersignal ingest remote-ok
uv run --no-sync python -m careersignal provider-status
uv run --no-sync python -m careersignal provider-listings jobicy
```

For Jooble Greece, set your own `JOOBLE_GR_API_KEY` in the environment and run `uv run --no-sync python -m careersignal ingest jooble-gr --keywords 'Python developer'`. If you keep settings in the ignored `.env` file, pass `--env-file .env` to `uv run`. Keep Jooble local until your registration terms have been checked for public use. Use a narrow query. Paginated providers have a 20-page budget per run. Jooble returns up to 20 results per page, and requests count toward the provider's quota. Remote OK returns a single feed.

Each successful non-preview run publishes a snapshot and leaves historical observations intact. An incomplete traversal publishes nothing. A search that exceeds the page budget returns `page_limit_reached`. Narrow the query before retrying. Ordinary failures leave the last complete snapshot visible as stale. Rate limits exclude the provider until a successful non-preview sync. The CLI shows any provider-specified retry deadline. An interrupted or failed traversal starts again from the first page.

Listing output includes employment type and seniority where the provider supplies usable labels. Published salary is shown with its currency and pay interval when both are available. Missing or ambiguous fields are returned as `null`.

#### Sync all configured providers

From the repository root, with the local database running and
`CAREERSIGNAL_DATABASE_URL` and `JOOBLE_GR_API_KEY` set in `.env`, run:

```bash
./scripts/sync-providers.sh
```

The script syncs providers in parallel. Once they finish, it links the current
observations in batches, even if a provider fails. It exits with an error if any provider
fails. The default Jooble query is `FastAPI`. To use another query, pass it as
an argument, for example `./scripts/sync-providers.sh "Django developer"`.
The script prints elapsed time for each provider, canonicalization, and the
total run. Refresh the dashboard after it finishes.

### Deduplication and data quality

Apply the current migrations and set `CAREERSIGNAL_DATABASE_URL` first. Run two fictional ingestions with different run IDs to create observations for a local deduplication demo.

```sh
uv run --env-file .env --no-sync python -m careersignal ingest-fictional
uv run --env-file .env --no-sync python -m careersignal ingest-fictional
uv run --env-file .env --no-sync python -m careersignal canonicalize
uv run --env-file .env --no-sync python -m careersignal dedup-scan
uv run --env-file .env --no-sync python -m careersignal dedup-candidates
uv run --env-file .env --no-sync python -m careersignal jobs
uv run --env-file .env --no-sync python -m careersignal ingestion-runs
uv run --env-file .env --no-sync python -m careersignal quality-report
uv run --no-sync python -m careersignal dedup-evaluate
```

Run `canonicalize` after syncing. It reuses a single compatible canonical job when a provider's stable listing ID matches and no conflicting evidence applies. Otherwise it creates a separate job. Each run processes up to 100 observations by default. Use `job JOB_UUID` to inspect source links and field provenance. Current job fields come from an eligible observation, with healthy providers preferred over stale ones.

Use `dedup-candidates --pending-only --limit 25` to browse the review queue. Pass the returned `next_offset` as `--offset` to fetch the next page. Use the source UUIDs from a strong candidate with `dedup-merge FIRST_UUID SECOND_UUID`. The command moves the observations of one stable provider listing together and returns a merge event ID. Use `dedup-reverse EVENT_ID` to restore the prior links and follow any refresh links recorded after the merge. Reverse newer dependent merges first. Title, company, and location matches alone require review.

For cross-provider matching, verify the identity on the employer's official site before recording it with `dedup-verify-identity SOURCE_UUID --employer-id EMPLOYER --evidence-url URL --requisition-id ID`. You can supply `--employer-job-url URL` in place of the requisition ID. Use the same employer ID for both observations. CareerInsights records the supplied source and uses the identity when scanning and merging.

### Market read API

Follow the [individual API instructions](#starting-and-stopping-individual-services)
to start or stop the local FastAPI server.

Open [the interactive API docs](http://127.0.0.1:8000/docs). The read API exposes
paged canonical jobs, job details with source evidence, provider status, and a
market summary. It reads stored data without triggering provider syncs.

### Google sign-in and local candidate profiles

Follow the [Google OAuth 2.0 sign-in guide](docs/google-sign-in.md) to create a
development project, register the web client, configure `.env`, and test profile
persistence. The guide includes a check for missing settings that keeps secrets private.

Google verifies your identity through OpenID Connect. CareerInsights saves your
profile in PostgreSQL. You can try the fictional sample without configuring Google.

### Vue dashboard

With Node.js 22.12 or newer and the web dependencies installed, follow the
[individual web instructions](#starting-and-stopping-individual-services) to
start or stop the Vue server.

Open [Jobs](http://127.0.0.1:5173/) to browse listings or [Market](http://127.0.0.1:5173/market) for breakdowns and provider coverage. The development server proxies
API calls to port 8000. Run `npm --prefix web run tsc` to check TypeScript and
Vue components without building. The production build runs the same check.

Enable the project's pre-commit hook once per clone with
`git config --local core.hooksPath .githooks`. It runs ESLint and the type check before
each commit, using the dependencies installed by `npm --prefix web ci`.

Run `npm --prefix web run lint` to check Vue and TypeScript or
`npm --prefix web run lint -- --fix` to apply supported fixes. Frontend CI
runs lint, tests, and the type-checked production build.

Run `npm --prefix web test` to test the Vue composables with Vitest. The tests
use fictional responses and run without the API, database, or live providers.

In **Job details**, select **Save company to watchlist**. Open **Watchlist**
to see current listings for a saved company or remove it. Saved companies
are stored in the browser you use to access the dashboard.

Use **Eligible locations** to match a provider-published region, country, or
broad label such as Anywhere. Jobicy supplies eligibility independently of job
location. Other providers contribute to the Location filter where they report
a location. Eligibility uses the published labels and does not expand regions
into countries.

For description-backed skill charts, apply pending migrations and refresh
Jobicy. The charts use extracted skill labels and display the number of
listings with usable descriptions for each role.

If provider status loads but jobs or market counts report an outdated schema,
run `docker compose run --rm migrate` with the same Compose project used by
the API (add `-p PROJECT` before `run` for a named project). This applies
pending migrations to that project's existing database volume.
If providers show zero observations after the API loads successfully, publish
a snapshot using the [provider ingestion command](#on-demand-provider-ingestion).
Then link the current observations to canonical jobs before refreshing the
dashboard:

```bash
uv run --env-file .env --no-sync python -m careersignal canonicalize
```

#### Provider refresh

Run FastAPI with one worker bound to `127.0.0.1` and a configured database.
Opening **Jobs** or **Market** starts the first sync if this API process has no
refresh run. The dashboard shows progress
and keeps any stored results visible while providers sync. Use the **Sync now**
icon beside the page title to run providers in parallel. Open the **Sync details**
icon to see each outcome and any reported retry time. After the run links the
available listings to canonical jobs, the dashboard reloads the stored results. Jooble Greece uses `JOOBLE_GR_API_KEY`
and `CAREERSIGNAL_JOOBLE_KEYWORDS` (defaults to `FastAPI`).

For unattended refresh, set `CAREERSIGNAL_REFRESH_INTERVAL_SECONDS` to an
interval that fits your provider quotas. The schedule starts after the first
interval and skips ticks while a sync is running. Use `0` to disable the schedule.
Keep the FastAPI instance private. Its refresh routes are for local operators.
Recent batch progress and idempotency keys are held in the running FastAPI process. Published provider snapshots remain in PostgreSQL.

Backend logs record refresh batch and provider run IDs, provider status, reason,
observation count, retry time, and elapsed time. Match `provider_run` on a
`refresh_provider_finished` event to `run` on a `provider_sync_error` event for
a more specific, sanitized failure detail. Unexpected failures report the
exception type and stage, not exception messages, URLs, credentials, or payloads.
An unconfigured optional Jooble provider does not by itself make a refresh partial.

For a dry run, send `POST /api/v1/refresh?dry_run=true` with a UUID
`Idempotency-Key` header. It returns the provider plan without contacting
providers or publishing data. Reuse the same key when retrying a real request
whose response was lost.

## Product principles

- Local-first and private by default; CV data must not leave the machine without explicit configuration and consent.
- Documented APIs and RSS feeds only—no scraping, private API reverse engineering, or authentication bypasses.
- Deterministic parsing, statistics, matching, and routing where an LLM is not necessary.
- Preserve source provenance and provider terms; do not assume full descriptions may be retained indefinitely.
- Conservative deduplication: false merges are more damaging than missed duplicates.
- Human approval before sending email, submitting an application, or disclosing personal data.
- Useful non-AI behavior when no model provider is available.
- Incremental milestones with measurable acceptance criteria.

## Architecture

CareerInsights is implemented as a modular monolith with independently testable
adapters and application use cases. FastAPI exposes the HTTP API and CLI entry
points, PostgreSQL/Supabase is the system of record, and Vue provides the web
interface. Provider adapters keep external payloads at the boundary and map
them into versioned source records and the canonical domain model.

See [the product requirements](docs/PRD.md), [architecture](docs/ARCHITECTURE.md), [provider portfolio](docs/PROVIDERS.md), [provider compliance review](docs/PROVIDER_COMPLIANCE.md), [roadmap](docs/ROADMAP.md), and [current project status](docs/STATUS.md).

## Status and decisions needed

See the [project status](docs/STATUS.md) for phase progress and verification evidence.

## Repository map

```text
src/careersignal/  Python domain, application, adapters, API, and CLI
web/               Vue and TypeScript frontend
db/                Migrations, seeds, and database quality checks
tests/             Backend unit, integration, contract, and end-to-end tests
benchmarks/        Deterministic benchmark fixtures and reports
docs/              Product, architecture, roadmap, ADRs, and diagrams
scripts/           Local development and verification helpers
```

## Contributing and agent guidance

Read [AGENTS.md](AGENTS.md) before making changes. Never commit secrets, personal CVs, provider dumps, or data whose terms do not permit redistribution.

## License

CareerInsights' code is licensed under [Apache-2.0](LICENSE). See [NOTICE](NOTICE) for project attribution. Third-party job listings remain subject to their providers' terms.

If you host a modified version, please credit CareerInsights in your About page.
