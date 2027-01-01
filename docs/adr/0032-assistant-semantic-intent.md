# 0032 - Preserve semantic intent in assistant search

- Status: Accepted — requested by project owner (2026-12-31)
- Date: 2026-12-31

## Context

The search planner could only express a request as predefined filters or as an
unsupported criterion. A concept that resembled a skill or role could become a
mandatory SQL filter and produce a misleading zero. Phrase-specific rules would
need maintenance for every topic and wording.

Full job descriptions are not stored. Model judgments can only use listing
metadata and the skill labels extracted during ingestion (ADR 0009).

## Decision

The planner separates a request by intent:

1. **Structured constraints**, applied in PostgreSQL only when the user clearly
   asks for them: company, location, eligibility, work policy, provider, a
   required tracked skill, and a role or job title.
2. **Semantic intent**, an opaque, bounded natural-language string for every
   other meaningful concept. It is never turned into SQL. A proposed skill
   outside the tracked vocabulary is moved here, because filtering on it would
   always return nothing.
3. **Unsupported requests**, only for things search cannot evaluate at all,
   such as performing actions or changing result order.

```mermaid
flowchart LR
    Q[Recent questions] --> P[Planner]
    P --> F[Structured filters in PostgreSQL]
    P --> R[Role-only title selection]
    R --> F
    F --> C[Bounded distinct canonical jobs]
    C -->|no semantic intent| O[Count and listings]
    C -->|semantic intent| J[Batched model judgments]
    Q --> J
    J --> V[Validate IDs, confidence and evidence]
    V --> O
```

Title selection receives only the role, so other concepts cannot remove
candidates before they are evaluated. Semantic evaluation receives the recent
questions in the user's wording, the planner's intent, and numbered listings.

### Evidence and provider permissions

Evidence is sanitized and length-limited. Jobicy, whose terms permit AI
applications, supplies title, company, location, work policy, eligibility,
seniority, employment type, and extracted skill labels. Remote OK and Jooble
supply only the title, the field already approved by ADR 0024, until their
terms are reviewed for wider model use. Descriptions, links, candidate
profiles, and CVs are never sent.

### Judgments

For each listing the model returns `match`, `no_match`, or
`insufficient_evidence`, with confidence from 0 to 1, a short rationale, and
references to supplied evidence fields. Every listing must be judged exactly
once. Unknown or duplicate IDs, references to fields that were not supplied, a
match or non-match without a reference, and malformed output fail the whole
search. A missing mention is not evidence that a concept does not apply.

Judgments are returned separately from listing fields and are never stored or
written to canonical records. Counts are computed by the application over
distinct canonical job IDs. The total counts jobs passing the structured
filters; model verdict counts are reported separately. Matches are listed
first, then listings with insufficient evidence.

### Bounds and consent

At most 200 candidates are evaluated, in sequential batches of 20. A larger set
fails and asks the user to narrow it, as in ADR 0024. Listings are reread after
evaluation and a change fails the request.

Listing details are more than titles, so semantic evaluation requires a
separate `listing_sharing_approved` request field for cloud and Ollama.
Existing provider routing, fallback, and attribution are unchanged. Judgments
are not cached.

This amends ADR 0024: title selection now receives the role instead of the
question context, and semantic evaluation may send the evidence above.

## Consequences

Arbitrary concepts reach model evaluation without new mappings. Results are
probabilistic, and many listings may have insufficient evidence because
descriptions are absent. A semantic request costs up to ten additional model
calls, and repeating it repeats them. A broad semantic request over more than
200 listings must be narrowed.

The planner's classification is itself probabilistic. The applied filters and
semantic intent are shown to the user, and live evaluation remains opt-in.

### Incremental search display (2027-01-01)

The UI consumes a POST event stream for the same consented, origin-restricted,
idempotent read-only search. Structured tool arguments are not natural-language
answers and are never displayed as raw partial JSON. Instead, actual search
stages emit text updates and completed, validated judgment batches emit
provisional listing rationales. These remain separate from final results:
the full candidate-set recheck and result validation still gate publication.
An error clears the provisional display, retains the question, and preserves
the existing HTTP error status and manual-retry policy. No streamed text is
added to logs or model-call traces. The non-streaming API remains available.

## Alternatives considered

- Keyword, regex, or phrase mappings: rejected as topic-specific.
- Embeddings and vector search: rejected; they add infrastructure without
  adding evidence.
- Storing full descriptions: needs a separate provider-rights and retention
  decision.
- Evaluating only the first 200 listings: rejected because partial counts are
  misleading.
