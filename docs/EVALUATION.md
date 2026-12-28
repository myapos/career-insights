# Deduplication baseline

## Phase 6 repeatable offline verification — 2026-12-28

Run `scripts/verification/phase6-offline.sh` from the repository root. It
runs existing synthetic backend and frontend tests for assistant routing,
research approvals, failure handling, idempotency, privacy, and AI settings.
The command makes no live provider calls. On 2026-12-28 it passed 173 backend
tests, with one PostgreSQL-dependent test and ten live evaluation cases skipped,
and 46 frontend tests. The full frontend suite separately passed 201 tests.

This selection does not run the FastAPI integration suite, exercise live
providers, verify factual entailment, or prove that every non-AI feature works
without a model. A full backend run in the current execution environment stalled
at the first FastAPI TestClient test; its outcome was not established. The
operator's manual workflow testing is useful qualitative evidence but has no
recorded scenarios or provider details. Live tests require separate explicit
approval for each external operation and synthetic inputs.

## Phase 6 local BYOK provider gate — 2026-12-26

**Provider & Source-Rights Exit Gate: VERIFIED (Local BYOK Mode)** by
project-owner sign-off on 2026-12-26. This is limited to users' own local
Tavily/Exa API keys; it does not authorize shared-key resale or multi-tenant
redistribution. The live application flag,
`CAREERSIGNAL_LIVE_RESEARCH_ENABLED`, defaults to `false`. Enabling live use
also requires the selected provider key. The project owner updated the sign-off on 2026-12-26 to cover open-web Stage 1 discovery and user-approved Stage 2 retrieval for local-first BYOK usage, enforced by `robots.txt`-compliant APIs, pre-request public DNS/URL safety checks, and ephemeral session-only retention of raw page text.

Search requires approval of the exact provider and query; each URL requires a
separate approval before Exa Contents. The adapter verifies the exact
URL safety and public DNS resolution immediately before Contents.
Tavily uses its bounded search snippet and sends `include_answer=False` and
`include_raw_content=False`; Exa search requests no Contents or summary. There
is no automatic fallback: switching to Exa requires a distinct approved run.

Each external operation uses a deterministic SHA-256 key derived from the
research run ID, stage, provider, and canonical payload. Successful response
objects are cached in memory for that run only; failed operations are not
cached. Structured audit events are attached to the workflow state and include
the operation key, provider, endpoint, target hosts, mode, outcome, and
reported credits when available. They omit API keys, query text, candidate
fields, and response bodies. Open-web search records an empty target-host list
because no target domains are specified; Exa Contents records its approved
target host. Excerpts and cache entries are purged when the
run is cleared, cancelled, expires, or the process exits. Benchmark reports
remain local and Git-ignored.

Run `uv run --no-sync pytest -q tests/test_company_research_providers.py` for
offline MockTransport tests covering idempotency, audit data, DNS rejection,
dry-run defaults, live-flag wiring, and separate approval stages. These tests
send no live provider requests and do not establish factual grounding or
publisher permission beyond the recorded owner clearance.

## Phase 6 company-research citation-ID checks

Run
`uv run --no-sync pytest -q tests/test_company_research.py`
for deterministic
fictional citation-ID cases. The fixtures check citation identifiers,
unsupported citations, dry-run behavior, approval interrupts, session
isolation, retry safety, and URL policy. The evaluator's
`unsupported_claim_count` currently counts unexpected citation identifiers,
not unsupported claims. It cannot determine whether answer text is entailed
by evidence. The checks do not establish factual grounding, live URL/redirect
safety, or provider retrieval accuracy.

Run `uv run --no-sync pytest -q tests/test_company_research_providers.py` for
offline Tavily and Exa request, source-scope, approval, failure and attribution
contracts using synthetic responses. These tests do not send live requests,
verify actual provider behavior, establish source rights, or measure grounding.

## Phase 6 assistant interpretation evaluation

The [pytest interpretation cases](../tests/test_assistant_interpretation_evaluation.py)
use only synthetic questions and are skipped unless the operator supplies
`--live-model-evaluation`. See the invocation and optional JUnit report in the
[README](../README.md#job-search-assistant).
On 2026-12-25, Cloudflare Workers AI model
`@cf/google/gemma-4-26b-a4b-it` initially scored 5/10 exact cases (50%) and
81/90 exact fields (90%). After refining role, eligibility, and unsupported
criteria guidance and making the employer-country fixture explicit, a rerun
scored 10/10 exact cases and 90/90 exact fields. The 10/10 result is a single
live run, not a reproducible provider guarantee; model results can vary.

## Phase 6 title-selection evaluation

The [pytest title cases](../tests/test_assistant_title_evaluation.py) use
[fictional labeled titles](../scripts/evaluation/assistant_title_cases.json).
They require `--live-model-evaluation`, the same explicit opt-in as the
interpretation cases. Each case checks the exact set of selected IDs and records
precision, recall, actual provider/model, fallback, dataset SHA-256, and request
latency in an optional JUnit report. Empty predictions have precision 1; empty
expected sets have recall 1. Invalid or repeated IDs fail the case.

Use the [README command](../README.md#job-search-assistant) for both evaluations.
For provider/model comparisons, run each configuration separately, preserve its
JUnit report, and compare the same case IDs and dataset fingerprints. Include
failed cases and actual fallback attribution when interpreting quality. Per-case
latency includes network and gateway overhead; repeated runs and representative
workloads are needed before drawing latency conclusions. These five small,
synthetic cases are a regression sample, not representative accuracy evidence.
A subsequent owner-run live evaluation is documented below; no new model comparison has been run.

### Owner-run live evaluation — 2026-12-28

The owner ran both pytest evaluations with Cloudflare Workers AI model
`@cf/google/gemma-4-26b-a4b-it`. All 10 interpretation cases and all five
title-selection cases matched their expected results; eight offline checks also
passed. The local JUnit report records dataset SHA-256 values
`cb73e109774260a7791ef7f2d84108bec4a2300b337a833ce0f472656a13c353`
(interpretation) and
`4c1839461df8cd85fce00aae9eff60b1a2f55428081c0de132d2f20b20c18ccd`
(title selection). Recorded request latencies ranged from 1.111 to 2.131 seconds
for interpretation and 0.496 to 0.901 seconds for title selection. These are
single-run, synthetic-case measurements including network and gateway overhead,
not representative latency or reliability estimates. No second provider or
model was compared. The owner-provided terminal output and the synthetic
[JUnit report](../report.xml) are the evidence for this run.

## Phase 6 Job assistant manual check

On 2026-12-26, the project owner confirmed that the Job assistant has been
manually tested. This is qualitative confirmation only: no test protocol,
scenarios, provider/model, or outcomes were recorded. It does not establish
coverage of individual routing/fallback cases or replace the structured
synthetic evaluation above.

Run `uv run --no-sync python -m careersignal dedup-evaluate` to reproduce this report. The evaluation uses eight fictional vacancy pairs and the `deterministic-v1` rules.

| Metric                      |     Result |
| --------------------------- | ---------: |
| Correct matches             |          3 |
| Incorrect matches           |          0 |
| Correctly kept separate     |          4 |
| Same vacancy sent to review |          1 |
| Precision                   | 100% (3/3) |
| Recall                      |  75% (3/4) |

Only a strong match counts as a positive prediction. Two pairs had identical descriptive metadata and lacked shared verified identity. One pair represented the same vacancy and the other represented distinct vacancies. Both were sent to review. This costs one match on the fixture set and prevents one false merge.

These are synthetic regression results. Performance on the live job market requires a larger labeled sample. The PostgreSQL suite separately verifies candidate persistence, operator-verified cross-provider identity, and merge reversal. This historical deduplication baseline is separate from the completed Phase 5 candidate-quality evaluation below.

## Experimental skill scenarios

Run `uv run --no-sync pytest -q tests/test_skill_scenario_experiment.py` for
fictional one- and two-year examples. The tests check horizon-specific
backtesting, as-of cutoffs, historical-error availability, interval coverage,
and rejection of incompatible provider or taxonomy evidence. These fixtures
verify calculation and leakage safeguards only; they do not establish
real-world predictive accuracy or calibration. The experimental baseline and
the conditions for publication are documented in
[ADR 0019](adr/0019-experimental-skill-scenarios.md).

## Candidate experience and employment ranking

Fictional API fixtures cover an optional experience floor, recognized and
unknown seniority, and exact employment-type filtering. The API validates
experience bounds and employment labels. Selecting a type excludes other,
missing, and unknown employment types.

## Candidate work setup ranking

The PostgreSQL API regression uses four fictional vacancies and a remote
preference. A listing with full skill overlap ranks first even though it
is on-site. The other three have equal skill overlap and rank remote,
unspecified, then hybrid. The response explains the work setup outcome
for each row. This fixture verifies ranking behavior. The final Phase 5
synthetic relevance evaluation is recorded below; broader and real-world
validation remain future work.

## Job description skill priorities

Fictional provider fixtures cover explicit required and preferred headings,
a skill listed under both headings, alternatives within a list item,
optional wording, unrelated sections, and hidden script content. API
coverage checks that the original evidence source and its classifications
stay together when a newer observation has only a title. These cases
verify rule behavior. Precision and coverage across varied listings still
need a labeled evaluation sample.

## Candidate role path evidence

The candidate API regression compares the fictional FastAPI profile with the
AI/ML Engineer role group. It checks distinct-job skill and explicit
requirements counts, selected-skill state, and an attributed source example.
The test verifies the query contract, not career outcome or learning claims.
The Phase 5 synthetic quality evaluation and its limits are recorded below.

## Skill vocabulary v4

Run `uv run --no-sync pytest -q tests/test_skill_evidence.py -k labeled`
to check eight labeled fictional descriptions. Six contain 22 expected
skill mentions across platform, data, backend, and frontend jobs. Two
contain only lookalike phrases. The regression requires all 22 expected
mentions and zero extra labels, with each description checked independently.

The examples exercise PostgreSQL aliases, standalone Angular and AngularJS,
ASP.NET versus .NET, and ordinary phrases such as airflow and spring boot
camps. These checks cover known cases. Live-market precision and recall still
need a larger labeled sample; the synthetic Phase 5 evaluation below does not
measure extraction from live descriptions.

## Candidate skill vocabulary v7

The candidate catalog is now fully covered by the versioned description
vocabulary. Twelve labeled fictional descriptions check 46 expected mentions,
including the 24 profile skills that previously could be selected but never
matched against job-description evidence. Ambiguous Go and R mentions require
language-specific context to avoid ordinary usage. Run
`uv run --no-sync pytest -q tests/test_skill_evidence.py` for these checks.
Refresh Jobicy observations to apply v7 to current stored evidence; existing
source records are not rewritten until a new provider observation is saved.

## Broader skill-extraction evaluation

This is supplementary Phase 5 evidence, not an exit-gate requirement. The
approved synthetic ranking and quality evaluation passed on 2026-12-24; no
additional sampling is required to keep Phase 5 complete.

Use `uv run --no-sync pytest -q -s tests/test_evaluate_skill_extraction.py --skill-evaluation-dataset=/path/to/labels.jsonl`
to compare the local extractor against a manually labeled JSONL dataset.
The optional test is skipped unless a dataset path is supplied; it reports
metrics without applying a quality threshold. A passing test means the dataset
was processed successfully, not that extraction quality met a target. Add
`--junitxml=evaluation-reports/skills.xml -o junit_family=legacy` to save
the report as a test property; first create the ignored `evaluation-reports`
directory with `mkdir -p evaluation-reports`. Reports contain dataset IDs and source labels and should be treated
as potentially sensitive. Each
line must contain an opaque `id`, a `description`, and `expected_skills` using
canonical labels from the skill vocabulary. An optional `source` field groups
metrics by provider or dataset cohort. The report includes overall and
per-source precision, recall, F1, exact-set accuracy, per-skill scores, and
mismatch IDs with missing/unexpected labels. It does not print descriptions or
make network requests.

Example record:

```json
{
  "id": "sample-001",
  "source": "provider-a",
  "description": "<p>Build Python services</p>",
  "expected_skills": ["Python"]
}
```

Only use descriptions that are permitted for this purpose. Keep real provider
data and generated reports outside the repository unless redistribution is
explicitly allowed. Labels should be assigned by human review against the
versioned taxonomy; the report measures whether a skill is present in each
description, not mention frequency or required/preferred classification. A
small exploratory real-description sample is described below; no broader
sample is planned for this phase.

### Assistant-reviewed Jobicy description sample — 2026-12-25

With explicit operator consent, one bounded Jobicy API page was sampled for
20 descriptions and Cloudflare Workers AI
(`@cf/google/gemma-4-26b-a4b-it`) generated draft labels. The assistant then
reviewed extractor/model disagreements against the text and taxonomy,
corrected five draft label sets, and reran the local evaluator. The
comparison scored 17/20 exact sets (85%), with 24 true positives, 3 false
positives, 0 false negatives, 88.9% precision, 100% recall, and 94.1% micro
F1. Remaining false positives were contextual: “Product Management” used as
a team name, “excel” used as a verb, and “Project Manager” used as a job title.

Descriptions and both label files remain in mode-restricted files under the
user's local data directory, not in the repository. This is a real-description
sample and useful error analysis, but **not human-verified ground truth**: draft
labels were AI-generated, and adjudication was performed by the assistant after
seeing extractor disagreements. The sample is small, from one page and one
provider, and is not representative. Treat the metrics as exploratory rather
than a formal accuracy claim or a basis for saying the extractor is generally
“good to go.” Independent human review of labels and a larger stratified sample
remain necessary for a defensible accuracy estimate.

## Phase 5 quality evaluation and verification

Phase 5 evaluation combines repeatable PostgreSQL fixtures, frontend and API
regressions, a headless browser check, and a local-only network check. Results
and limits are recorded below. Synthetic results do not estimate real-world
hiring success.

### Agreed Phase 5 evaluation criteria

The user approved the following on 2026-12-24:

- Use 10 fictional candidate profiles with independently labeled fictional
  listings. For each profile with at least 10 returned jobs, at least 8 of the
  first 10 must match one or more selected skills. Report each profile
  separately. A profile returning fewer than 10 results is inconclusive for
  this threshold, while its returned results are still checked.
- Separately report target-role relevance for the same top results. A role-
  relevant job must fit the fictional target role (or a closely related role),
  match a selected skill, and respect explicitly selected filters. This is a
  baseline for the original matcher. The expanded run also tests an explicit
  target role with an 8/10 relevance threshold.
- Every checked factual claim must be supported by its underlying source
  evidence. Report supported and unsupported counts and uncheckable claims
  separately; do not silently count uncheckable claims as supported.
- Every returned job must respect explicitly selected hard filters, including
  applicant eligibility and employment type. Work setup and seniority are
  ranking preferences, not hard filters, and must be assessed as such.
- Label uncertain cases separately, show actual numerators and denominators,
  and publish per-profile results and failures. The numerical 8/10 target is
  not met by inconclusive cases or unsupported extrapolation.

The two runs below record the original baseline and the expanded fixture.

### Phase 5 fictional PostgreSQL evaluation — 2026-12-24

The repeatable [pytest evaluation fixture](../scripts/evaluation/test_phase5_quality.py), collected in normal pytest runs,
ran the production matching and career-guidance read models against an empty,
migrated PostgreSQL 17 database. It defines 48 fictional listings across four
role groups, a listing without skill evidence, and 10 fictional profiles. Skill,
role, location, employment, and requirement labels are authored in the fixture
and checked against the returned results. The fixture supplies structured skill
evidence directly: it does not evaluate extraction from actual descriptions,
UI wording, or end-to-end HTTP and browser behavior. These small, deliberately
simple synthetic cases do not estimate real-world relevance or hiring outcomes.

| Fictional profile            | Returned | Skill overlap in top results | Target role in top results | 8/10 result  |
| ---------------------------- | -------: | ---------------------------: | -------------------------: | ------------ |
| Data, Python/SQL             |       20 |                        10/10 |                       7/10 | Pass         |
| Data, Germany/full-time      |        2 |                          2/2 |                        1/2 | Inconclusive |
| Frontend, JavaScript/React   |       10 |                        10/10 |                      10/10 | Pass         |
| Frontend, Greece             |        2 |                          2/2 |                        2/2 | Inconclusive |
| Platform, full-time          |       12 |                        10/10 |                       6/10 | Pass         |
| Platform, Germany            |        7 |                          7/7 |                        3/7 | Inconclusive |
| AI/ML, Python/PyTorch        |       20 |                        10/10 |                       4/10 | Pass         |
| AI/ML, Greece/contract       |        5 |                          5/5 |                        2/5 | Inconclusive |
| Career change to frontend    |       20 |                        10/10 |                       3/10 | Pass         |
| Rare skill, Germany/contract |        0 |                          0/0 |                        0/0 | Inconclusive |

- **Initial baseline:** the first 48-listing fixture had five profiles with
  enough results to score and five inconclusive profiles. Its 38 of 66 target
  role matches exposed the ranking gap. This baseline was superseded by the
  expanded target-role evaluation below.
- **Hard filters:** 0 violations in 28 returned jobs for profiles using at
  least one eligibility or employment filter. The zero-result case cannot
  establish filter behavior by itself. Work setup and seniority are ranking
  preferences and were not graded as hard filters.
- **Guidance evidence:** 134 of 134 checked database claims agreed with the
  fictional source labels; 0 were unsupported. Checks covered role totals,
  description coverage, skill membership, mention and priority counts, profile
  selection, and example source URLs. Open-ended portfolio, learning, and
  interview suggestions were uncheckable against those labels and not counted.
  This is not a review of every possible claim or UI-generated sentence.

To repeat, use a **new disposable database** with the migrations in
`db/bootstrap.sql` applied and no seeded data. Never point this variable at a
personal or shared database. The test refuses databases containing provider,
canonical job, or source-record rows and rolls back its fixture:

```sh
CAREERSIGNAL_EVALUATION_DATABASE_URL='postgresql://USER:PASSWORD@HOST:PORT/DB' \
  uv run --no-sync pytest -q -s scripts/evaluation/test_phase5_quality.py
```

A pytest pass means no assertion failed; inspect the printed per-profile report
for inconclusive outcomes. The expanded run asserts a pass for each profile.

### Phase 5 target-role ranking evaluation — 2026-12-24

The updated [evaluation](../scripts/evaluation/test_phase5_quality.py) ran the
production PostgreSQL read models with ten fictional profiles and 576 fictional
listings. It repeats twelve manually defined skill combinations per role twelve
times, varying fictional source identities. This repetition supplies enough
eligible results to measure each threshold, but **does not provide independent
examples**: the sample remains highly artificial, and its results do not
measure real-world suitability or extraction accuracy.

| Profile                    | Skill overlap, top 10 | Target role before / after, top 10 |
| -------------------------- | --------------------: | ---------------------------------: |
| Data, Python/SQL           |                 10/10 |                      10/10 → 10/10 |
| Data, Germany/full-time    |                 10/10 |                      10/10 → 10/10 |
| Frontend, JavaScript/React |                 10/10 |                      10/10 → 10/10 |
| Frontend, Greece           |                 10/10 |                      10/10 → 10/10 |
| Platform, full-time        |                 10/10 |                      10/10 → 10/10 |
| Platform, Germany          |                 10/10 |                      10/10 → 10/10 |
| AI/ML, Python/PyTorch      |                 10/10 |                      10/10 → 10/10 |
| AI/ML, Greece/contract     |                 10/10 |                       0/10 → 10/10 |
| Career change to frontend  |                 10/10 |                       0/10 → 10/10 |
| Data, Germany/contract     |                 10/10 |                      10/10 → 10/10 |

Across the ten profiles, all met the agreed 8/10 skill-overlap threshold and
all met the new 8/10 target-role ranking target. There were 0 hard-filter
violations in 120 returned jobs from profiles with eligibility or employment
filters. All 138 checked structured guidance claims were supported by the
fixture, with no unsupported claims. Open-ended suggestions remain ungraded.
A separate zero-result case and a target role with no matches were also checked;
the latter still returns skill matches from other roles.

Target role is a ranking preference, not an eligibility filter: matching role
groups sort before other groups, then skill overlap and existing work setup,
seniority, and experience preferences order jobs within each group. The result
limit remains 20, so other roles appear only if they fit within that limit.
Role-group classification is rule-based and can be imperfect. When no target
role is selected, the previous ranking remains in effect.

### Phase 5 exit verification

The synthetic gate passed on 2026-12-24. Expected skill, role and filter
labels were defined separately from the ranking query. The same author
prepared and checked the fixtures. Independent human review and broader
real-world validation are future work.

A headless Chrome check on the Candidate page selected Python, chose Data
Engineer, requested matches, confirmed the target-role label and removed
the role. The stale label disappeared. The fictional comparison response
represented ten jobs, eight covered descriptions, and SQL in five of those
eight, including three required and one preferred. The page showed the
expected coverage, selected-skill overlap, SQL frequency, required and
preferred counts, source link, and empty-strength explanation.
These are seven UI assertions over one fixed response. They are not additional
independent source claims, so they are reported separately from the 138 SQL
claims rather than added into a combined claim count. The browser fixture also
verified that target-role selection and removal update the match state.
The browser used a separate fixture for display. Portfolio exercises and
interview prompts are suggestions and questions, excluded from factual counts.

Chrome recorded only loopback HTTP traffic during the fictional flow.
The [candidate API](../src/careersignal/api.py) uses local database queries
for matching and guidance. [CV import](../src/careersignal/cv_import.py)
runs a local worker. Google handles identity separately. No cloud model
client is wired into these paths. With a Python audit hook rejecting
`socket.connect` and `socket.getaddrinfo` in the test process, 28 tests
passed with zero connection attempts and two database tests skipped
(`pytest tests/test_cv_import.py tests/test_candidate_profile.py tests/test_api.py -k 'candidate or cv_import or profile'`).
The hook covers the parent process. Worker behavior was checked by source
inspection. Repeat these checks when introducing Phase 6 model routing.
