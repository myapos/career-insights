#!/usr/bin/env bash
# Run the Phase 6 regression evidence without live provider requests.
set -euo pipefail
cd "$(dirname "$0")/../.."

uv run --no-sync pytest -q \
  tests/test_assistant.py tests/test_llm_gateway.py \
  tests/test_company_research.py tests/test_company_research_providers.py \
  tests/test_company_research_generation.py \
  tests/test_assistant_interpretation_evaluation.py \
  tests/test_assistant_title_evaluation.py \
  tests/test_assistant_evaluation_contract.py
npm --prefix web test -- \
  src/features/assistant \
  src/features/company-research \
  src/features/candidate/AiSettings.spec.ts \
  src/features/candidate/utils/useAiSettings.spec.ts \
  src/shared/utils/useInferenceProvider.spec.ts
