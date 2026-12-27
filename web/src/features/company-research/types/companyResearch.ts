export interface ResearchSource {
  source_id: string
  title: string
  url: string
  provider: string
  snippet: string
}

export interface ResearchEvidence {
  source_id: string
  title: string
  url: string
  provider: string
  retrieved_at: string
  excerpt: string
}

export interface ResearchConversationTurn {
  question: string
  answer: string
  provider?: string
  model?: string
}

export interface ResearchDraft {
  text: string
  provider: string
  model: string
  source_ids: string[]
  profile_fields: string[]
}

export interface CompanyResearchRun {
  run_id: string
  status: string
  provider: string
  query?: string
  search_hash?: string
  search_approval_version?: number
  source_approval_version?: number
  sources: ResearchSource[]
  approved_source_ids?: string[]
  evidence: ResearchEvidence[]
  conversation: ResearchConversationTurn[]
  draft: ResearchDraft | null
  error?: string | null
  retryable?: boolean
  generation_routing?: { cloudflare_model: string | null; openrouter_model: string | null }
  source_ids?: string[]
  profile_fields?: string[]
}
