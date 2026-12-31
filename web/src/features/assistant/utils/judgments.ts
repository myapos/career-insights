import type { SemanticEvaluation } from '@/features/assistant/types/assistant'

const verdictLabels = {
  match: 'AI judged a match',
  no_match: 'AI judged not a match',
  insufficient_evidence: 'Insufficient evidence',
} as const

export function judgmentFor(evaluation: SemanticEvaluation | null | undefined, jobId: string) {
  const judgment = evaluation?.judgments.find((item) => item.id === jobId)
  if (!judgment) return null
  return {
    label: verdictLabels[judgment.verdict],
    confidence: `${Math.round(judgment.confidence * 100)}% model confidence`,
    rationale: judgment.rationale,
    evidence: judgment.evidence.map((field) => field.replace('_', ' ')).join(', ') || 'none',
  }
}

export function evaluationSummary(evaluation: SemanticEvaluation) {
  const { status, candidate_count: total, match_count: matched, no_match_count: unmatched, insufficient_count: unknown } = evaluation
  if (status === 'no_candidates') return 'No stored listing met the structured filters, so nothing was judged.'
  if (status === 'insufficient_evidence') {
    return `Insufficient evidence: no listing could be confirmed as a match and ${unknown} of ${total} could not be judged. This does not mean that none match.`
  }
  if (status === 'no_match') return `AI judged none of the ${total} listings a match, using limited listing details.`
  return `AI judged ${total} listings: ${matched} matched, ${unmatched} did not, ${unknown} had insufficient evidence.`
}
