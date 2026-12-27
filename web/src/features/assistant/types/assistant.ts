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

export interface SearchResponse {
  filters: {
    query: string
    role_search: boolean
    title_terms: string[]
    skill: string
    location: string
    role_family: string
    eligibility: string
    work_policy: string
    unsupported: string[]
  }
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
