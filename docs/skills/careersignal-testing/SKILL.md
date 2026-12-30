---
name: careersignal-testing
description: Design and run deterministic CareerSignal migration, provider-contract, and regression tests.
---

# Testing

Choose the smallest test layer that exercises the behavior. Use fictional fixtures, fake clocks for cooldowns, and deterministic provider doubles.

- Name new Python tests `test_should_<expected_behavior>` so pytest's verbose output describes the outcome, as Vue test descriptions do. Include the relevant condition when it clarifies the behavior; use descriptive parameter IDs for cases that would otherwise be ambiguous. Improve existing names when changing those tests, without renaming unrelated tests or breaking documented test selectors unnecessarily.
- Verify changed migrations and seeds against empty local PostgreSQL.
- For adapter changes, test applicable paging, malformed responses, quota exclusion, and recovery. Verify healthy sources continue contributing.
- Include same-vacancy fixtures that preserve both source links and nearly identical distinct vacancies that stay separate.
- Test retention expiry and permitted history with a controlled clock.
- Report the tests run and any checks blocked by missing tooling or services.
