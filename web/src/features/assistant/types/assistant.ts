export interface AssistantJob {
  id: string
  title: string
  company: string
  location_text: string | null
  work_policy: string | null
  observed_at: string | null
  display_provider_id: string
  display_source_url: string
  stale: boolean
}

export interface ListingJudgment {
  id: string
  verdict: 'match' | 'no_match' | 'insufficient_evidence'
  confidence: number
  rationale: string
  evidence: string[]
}

export interface SemanticEvaluation {
  intent: string
  status: 'matched' | 'no_match' | 'insufficient_evidence' | 'no_candidates'
  candidate_count: number
  match_count: number
  no_match_count: number
  insufficient_count: number
  selected_ids: string[]
  judgments: ListingJudgment[]
  models: { provider: string; model: string; fallback_reason: string | null }[]
}

export interface SearchResponse {
  filters: {
    query: string
    role: string
    skill: string
    location: string
    eligibility: string
    work_policy: string
    provider: string
    semantic_intent: string
    unsupported: string[]
  }
  semantic_evaluation: SemanticEvaluation | null
  jobs: AssistantJob[]
  role_matching: {
    candidate_count: number
    selected_titles: string[]
    models: { provider: string; model: string; fallback_reason: string | null; cached: boolean }[]
  } | null
  total: number
  provider: string
  model: string
  planning_cached: boolean
  fallback_reason?: string | null
}

export interface AssistantTurn {
  question: string
  result: SearchResponse
}
