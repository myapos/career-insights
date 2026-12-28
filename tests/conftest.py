"""Pytest options for explicitly approved live model evaluations."""

import os
from collections.abc import Iterator

import httpx
import pytest

from careersignal.llm_gateway import CloudflareSettings, OpenRouterSettings


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--provider-benchmark-preview",
        action="store_true",
        default=False,
        help="show proposed benchmark searches without provider requests",
    )
    parser.addoption(
        "--live-provider-benchmark",
        action="store_true",
        default=False,
        help="enable interactive company provider benchmark approvals",
    )
    parser.addoption(
        "--skill-evaluation-dataset",
        default=None,
        help="path to a locally labeled skill-extraction JSONL dataset",
    )
    parser.addoption(
        "--live-model-evaluation",
        action="store_true",
        default=False,
        help="approve sending synthetic evaluation cases to a cloud model",
    )


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    requirements = (
        ("live_model_evaluation", "--live-model-evaluation"),
        ("live_provider_benchmark", "--live-provider-benchmark"),
        ("provider_benchmark_preview", "--provider-benchmark-preview"),
        ("skill_dataset_evaluation", "--skill-evaluation-dataset"),
    )
    for marker, option in requirements:
        if config.getoption(option):
            continue
        skip = pytest.mark.skip(reason=f"requires explicit {option}")
        for item in items:
            if marker in item.keywords:
                item.add_marker(skip)


@pytest.fixture(scope="module")
def model_settings() -> tuple[OpenRouterSettings, CloudflareSettings]:
    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    cloudflare = CloudflareSettings(
        account_id=os.getenv("CLOUDFLARE_ACCOUNT_ID", "").strip(),
        api_token=os.getenv("CLOUDFLARE_API_TOKEN", "").strip(),
        free_plan_confirmed=(
            os.getenv(
                "CAREERSIGNAL_CLOUDFLARE_FREE_PLAN_CONFIRMED", ""
            ).casefold()
            == "true"
        ),
    )
    if not api_key and not cloudflare.enabled:
        pytest.fail("Configure Cloudflare Workers AI or OpenRouter first")
    return (
        OpenRouterSettings(
            api_key=api_key,
            model=os.getenv("CAREERSIGNAL_OPENROUTER_MODEL", "").strip(),
            cloud_enabled=bool(api_key),
        ),
        cloudflare,
    )


@pytest.fixture(scope="module")
def model_client() -> Iterator[httpx.Client]:
    with httpx.Client(follow_redirects=False, timeout=30) as client:
        yield client
