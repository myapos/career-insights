# 0031 - Local AI observability

- Status: Accepted — agreed with project owner (2026-12-31)
- Date: 2026-12-31

## Context

Phase 6 needs useful model-call traces and repeatable comparisons while
keeping candidate and workflow content private. The three model-backed flows
are assistant search, company research answers, and cover-letter previews.

## Decision

Use an optional local Langfuse deployment. Tracing is disabled by default and
must not prevent the application from working if Langfuse is unavailable.
CareerSignal calls each exported model-call record a **model-call trace** to
distinguish it from the in-memory research workflow progress events described
in [ADR 0030](0030-research-execution-stream.md). Langfuse calls the generation
within that trace an observation; its API field names retain that terminology.
Do not trace signed-out real-workflow activity. Treat the local installation
and Langfuse interface as belonging to a trusted operator; this is not a
multi-user access-control boundary. Synthetic evaluations remain a separate,
explicitly enabled operator workflow.
Trace model calls across Ollama, Cloudflare Workers AI, and OpenRouter, including
fallback attribution where available. Record bounded, sanitized metadata such
as workflow, provider, model, timing, outcome, and failure category. Do not
send real questions, prompts, responses, job content, research excerpts, CVs,
candidate data, credentials, or raw provider payloads to Langfuse.

An assistant search groups its model-call traces in one Langfuse trace with a
summary record: whether it needed semantic judgment, its outcome and fixed
failure category, model-call count, cache and role-matching flags, evaluation
status, and candidate and verdict counts. The project owner chose metadata only
on 2026-12-31; question, intent, and filter text are not exported
([ADR 0032](0032-assistant-semantic-intent.md)).

Synthetic evaluation input and output may be traced only with a separate
explicit opt-in; regular workflow input must never be treated as synthetic
because a global content flag is enabled. Keep application prompt templates in
the repository. Identify the code revision used for evaluation; record whether
the working tree was dirty or the revision is unavailable. The same clean
revision and synthetic cases should be used for model comparisons. Individual
prompt version identifiers or Langfuse prompt management can be considered if
revision-level traceability proves insufficient.

The operator manages local trace deletion manually in Langfuse. CareerSignal
does not schedule deletion or enforce a retention period. The project owner
removed automatic 30-day retention from this phase on 2026-12-31. A read-only
preview can count older root-observation candidates; it is not a complete
trace inventory and does not prove that data has been deleted. The owner
removed the preview controls from Settings because the incomplete count does
not support manual cleanup. The preview API and stored settings remain in
place. Keep Langfuse credentials server-side. Datasets, media, other stores,
and backups require
separate consideration; deleting traces alone is not a complete erasure
guarantee. Previously accepted deletion requests may still complete.

A future shared live deployment requires a separate security decision and
verified user isolation before exposure. In particular, tags and a shared
project's viewer role are not sufficient access controls. Review access,
retention, deletion, and cross-user denial tests for that deployment; do not
assume the local operator model is suitable.

Comparisons run separately and explicitly against at least two selected
provider/model configurations using the same application templates and
synthetic cases. Report quality, errors, actual provider/model and fallback,
and repeated latency with limitations. Langfuse helps inspect model-call traces;
it does not automatically improve prompts or models.

## Consequences

Metadata-only real-workflow traces cannot reproduce content-dependent errors.
Investigate those through manual testing and add synthetic regression cases.
Enabling local tracing does not grant consent for model calls or approve live
evaluations. Configuration, implementation, retention, and benchmark evidence
remain to be verified before closing the Phase 6 outcome.
