import copy
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from scripts.validate_providers import Benchmark, report

SCRIPT = (
    Path(__file__).resolve().parents[1] / "scripts" / "validate_providers.py"
)


def example() -> dict[str, Any]:
    return {
        "sessions": [
            {
                "company": "Stripe",
                "provider": "tavily",
                "searches": [
                    {
                        "query": "Stripe engineering",
                        "approved_query": "Stripe engineering",
                        "results": [
                            {
                                "url": "https://example.com/official",
                                "classification": "official",
                            },
                            {
                                "url": "https://example.org/noise",
                                "classification": "aggregator",
                            },
                        ],
                    }
                ],
                "approved_urls": ["https://example.com/official"],
                "extractions": [
                    {
                        "url": "https://example.com/official",
                        "quality": "usable",
                    }
                ],
                "reported_credits": 1,
                "reported_cost_usd": "0.008",
            }
        ]
    }


def test_report_uses_reviewed_metadata_without_source_content() -> None:
    benchmark = Benchmark.model_validate(example())
    output = report(benchmark)
    assert (
        "| Stripe | large | tavily | yes | 1/2 | 1/1 | 1 | 0.008 |" in output
    )
    assert "tavily official-domain hits: 1/1" in output
    assert "exa official-domain hits: 0/0" in output
    assert "Sessions supplied: 1/20" in output
    assert "Stripe engineering" not in output
    assert "example.com" not in output


@pytest.mark.parametrize(
    "change",
    [
        "unapproved_query",
        "unapproved_url",
        "undiscovered_url",
        "too_many_searches",
        "too_many_urls",
        "raw_content",
        "conflicting_classification",
        "duplicate_session",
        "invalid_cost",
    ],
)
def test_rejects_unapproved_over_budget_or_unsafe_metadata(
    change: str,
) -> None:
    data = example()
    session = data["sessions"][0]
    search = session["searches"][0]
    if change == "unapproved_query":
        search["approved_query"] = "different query"
    elif change == "unapproved_url":
        session["extractions"][0]["url"] = "https://example.org/noise"
    elif change == "undiscovered_url":
        session["approved_urls"] = ["https://example.net/not-discovered"]
    elif change == "too_many_searches":
        session["searches"] = [copy.deepcopy(search) for _ in range(5)]
    elif change == "too_many_urls":
        session["approved_urls"] = [
            f"https://example.org/{i}" for i in range(4)
        ]
    elif change == "raw_content":
        session["extractions"][0]["raw_content"] = "private page text"
    elif change == "conflicting_classification":
        search["results"].append(
            {
                "url": "https://example.com/official",
                "classification": "aggregator",
            }
        )
    elif change == "duplicate_session":
        data["sessions"].append(copy.deepcopy(session))
    else:
        session["reported_cost_usd"] = "NaN"
    with pytest.raises(ValidationError):
        Benchmark.model_validate(data)


def test_cli_rejects_input_outside_ignored_directory(tmp_path: Path) -> None:
    path = tmp_path / "input.json"
    path.write_text(json.dumps(example()), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "gitignored benchmark directory" in result.stderr
    assert not (tmp_path / "report.md").exists()
