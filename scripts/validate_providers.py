"""Offline analysis of reviewed company-research benchmark metadata.

This tool does not call providers or load credentials. Live collection remains
disabled until the provider access and publisher-rights checks are complete.
"""

import argparse
import json
import os
from decimal import Decimal
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)

ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = ROOT / ".local" / "company-research-benchmark"
COMPANIES = {
    "Stripe": "large",
    "Shopify": "large",
    "Atlassian": "large",
    "Linear": "mid-market candidate",
    "PostHog": "mid-market candidate",
    "Retool": "mid-market candidate",
    "Supabase": "mid-market candidate",
    "Basecamp": "small candidate",
    "Buttondown": "small candidate",
    "Tuple": "small candidate",
}


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Result(StrictModel):
    url: str = Field(min_length=1, max_length=2048)
    classification: Literal[
        "official", "credible", "aggregator", "other", "unknown"
    ]

    @model_validator(mode="after")
    def valid_url(self) -> "Result":
        try:
            parts = urlsplit(self.url)
            valid = (
                parts.scheme in {"http", "https"}
                and bool(parts.hostname)
                and parts.username is None
                and parts.password is None
                and parts.port in (None, 80, 443)
            )
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("invalid result URL")
        return self


class Search(StrictModel):
    query: str = Field(min_length=1, max_length=400)
    approved_query: str = Field(min_length=1, max_length=400)
    results: list[Result] = Field(max_length=20)

    @model_validator(mode="after")
    def approved(self) -> "Search":
        if self.query != self.approved_query:
            raise ValueError("search query was not explicitly approved")
        return self


class Extraction(StrictModel):
    url: str
    quality: Literal["usable", "partial", "unusable", "failed"]


class Session(StrictModel):
    company: str
    provider: Literal["tavily", "exa"]
    searches: list[Search] = Field(min_length=1, max_length=4)
    approved_urls: list[str] = Field(max_length=3)
    extractions: list[Extraction] = Field(max_length=3)
    reported_credits: int | None = Field(default=None, ge=0)
    reported_cost_usd: str | None = None

    @model_validator(mode="after")
    def validate_session(self) -> "Session":
        if self.company not in COMPANIES:
            raise ValueError("company is not in the proposed benchmark")
        discovered = {
            result.url for search in self.searches for result in search.results
        }
        classifications: dict[str, str] = {}
        for search in self.searches:
            for result in search.results:
                previous = classifications.setdefault(
                    result.url, result.classification
                )
                if previous != result.classification:
                    raise ValueError("conflicting source classifications")
        selected = set(self.approved_urls)
        extracted = [item.url for item in self.extractions]
        if len(selected) != len(self.approved_urls):
            raise ValueError("duplicate approved URL")
        if not selected <= discovered:
            raise ValueError("approved URL was not discovered in this session")
        if (
            len(set(extracted)) != len(extracted)
            or not set(extracted) <= selected
        ):
            raise ValueError("extraction was duplicated or not approved")
        if self.reported_cost_usd is not None:
            try:
                cost = Decimal(self.reported_cost_usd)
            except ArithmeticError as exc:
                raise ValueError("invalid reported cost") from exc
            if not cost.is_finite() or cost < 0:
                raise ValueError("invalid reported cost")
        return self


class Benchmark(StrictModel):
    sessions: list[Session] = Field(max_length=20)

    @model_validator(mode="after")
    def unique_sessions(self) -> "Benchmark":
        keys = [
            (session.company, session.provider) for session in self.sessions
        ]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate provider/company session")
        return self


def report(benchmark: Benchmark) -> str:
    lines = [
        "# Company research benchmark (local, confidential)",
        "",
        "Offline reviewed metadata only; this tool does not call providers.",
        "Company size categories and official-source classifications require "
        "independent verification.",
        "Each provider/company pair is an independent session.",
        "Costs are provider-reported inputs, not inferred or allocated "
        "charges.",
        "",
        "| Company | Group | Provider | Official hit | Noise / results | "
        "Usable / attempted | Credits | USD |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for session in sorted(
        benchmark.sessions, key=lambda item: (item.company, item.provider)
    ):
        results = {
            result.url: result.classification
            for search in session.searches
            for result in search.results
        }
        noise = sum(
            classification in {"aggregator", "other"}
            for classification in results.values()
        )
        usable = sum(item.quality == "usable" for item in session.extractions)
        official = "yes" if "official" in results.values() else "no"
        credits = (
            str(session.reported_credits)
            if session.reported_credits is not None
            else "unknown"
        )
        cost = session.reported_cost_usd or "unknown"
        lines.append(
            f"| {session.company} | {COMPANIES[session.company]} | "
            f"{session.provider} | {official} | {noise}/{len(results)} | "
            f"{usable}/{len(session.extractions)} | {credits} | {cost} |"
        )
    lines.extend(
        [
            "",
            f"Sessions supplied: {len(benchmark.sessions)}/20.",
            "Noise is the share of unique URLs reviewed as aggregator or "
            "other; "
            "unknown classifications are not counted as noise.",
            "Quality is a human-reviewed label, not an automated assessment.",
            "Raw page text, snippets, queries and URLs are excluded from this "
            "report.",
            "",
        ]
    )
    for provider in ("tavily", "exa"):
        sessions = [
            session
            for session in benchmark.sessions
            if session.provider == provider
        ]
        hits = sum(
            any(
                result.classification == "official"
                for search in session.searches
                for result in search.results
            )
            for session in sessions
        )
        lines.append(
            f"{provider} official-domain hits: {hits}/{len(sessions)}"
        )
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Analyze locally reviewed benchmark metadata. No network "
            "requests or credentials are used."
        )
    )
    parser.add_argument(
        "input",
        type=Path,
        help="JSON metadata file inside .local/company-research-benchmark",
    )
    args = parser.parse_args()
    root = RESULTS_DIR.resolve()
    input_path = args.input.resolve()
    if not input_path.is_relative_to(root):
        parser.error("input must be inside the gitignored benchmark directory")
    try:
        data = json.loads(input_path.read_text(encoding="utf-8"))
        benchmark = Benchmark.model_validate(data)
    except (OSError, UnicodeError, json.JSONDecodeError, ValidationError):
        parser.error("invalid or unreadable benchmark metadata")
    output = root / "report.md"
    if output.is_symlink():
        parser.error("report must not be a symbolic link")
    try:
        fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(report(benchmark))
    except OSError:
        parser.error("unable to write the local benchmark report")
    print(f"Local report written to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
