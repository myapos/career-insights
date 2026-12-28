import io
import json
from pathlib import Path
from typing import Callable, cast

import pytest

from scripts.evaluation.evaluate_skill_extraction import (
    evaluate_examples,
    load_examples,
)


def test_evaluation_reports_skill_scores_without_description_text() -> None:
    dataset = io.StringIO(
        '{"id":"job-001","source":"fixture-a",'
        '"description":"<p>Python and SQL</p>",'
        '"expected_skills":["Python"]}\n'
        '{"id":"job-002","source":"fixture-a",'
        '"description":"React to customer alerts",'
        '"expected_skills":[]}\n'
        '{"id":"job-003","source":"fixture-b",'
        '"description":"<p>React.js</p>",'
        '"expected_skills":["React"]}\n'
    )
    report = evaluate_examples(load_examples(dataset))

    assert report["overall"] == {
        "examples": 3,
        "exact_matches": 2,
        "exact_match_rate": 2 / 3,
        "true_positive": 2,
        "false_positive": 1,
        "false_negative": 0,
        "precision": 2 / 3,
        "recall": 1.0,
        "f1": 0.8,
        "unusable_descriptions": 0,
    }
    assert report["per_skill"] == {
        "Python": {
            "support": 1,
            "precision": 1.0,
            "recall": 1.0,
            "f1": 1.0,
        },
        "React": {
            "support": 1,
            "precision": 1.0,
            "recall": 1.0,
            "f1": 1.0,
        },
        "SQL": {
            "support": 0,
            "precision": 0.0,
            "recall": None,
            "f1": 0.0,
        },
    }
    by_source = cast(dict[str, dict[str, object]], report["by_source"])
    assert by_source["fixture-a"]["examples"] == 2
    assert report["mismatches"] == [
        {
            "id": "job-001",
            "source": "fixture-a",
            "missing": [],
            "unexpected": ["SQL"],
        }
    ]
    assert "Python and SQL" not in json.dumps(report)


def test_evaluation_rejects_unknown_skill_labels() -> None:
    dataset = io.StringIO(
        '{"id":"job-001","description":"Python",'
        '"expected_skills":["Unknown skill"]}\n'
    )
    with pytest.raises(ValueError, match="Unknown skill labels on line 1"):
        load_examples(dataset)


@pytest.mark.skill_dataset_evaluation
def test_labeled_skill_dataset(
    request: pytest.FixtureRequest,
    record_property: Callable[[str, object], None],
) -> None:
    dataset = Path(request.config.getoption("--skill-evaluation-dataset"))
    with dataset.open(encoding="utf-8") as stream:
        report = evaluate_examples(load_examples(stream))
    # The report deliberately contains no description text. Dataset IDs and
    # source labels may still be sensitive; report only when explicitly asked.
    output = json.dumps(report, indent=2, sort_keys=True)
    record_property("skill_extraction_report", output)
    print(output)
