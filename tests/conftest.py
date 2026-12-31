"""Pytest options for explicitly approved live model evaluations."""

import os
import subprocess
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

from careersignal.llm_gateway import (
    CloudflareSettings,
    OllamaSettings,
    OpenRouterSettings,
    configured_ollama,
)


def evaluation_revision() -> tuple[str, str]:
    """Identify the code under test without exposing local file names."""
    root = Path(__file__).resolve().parent.parent
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD"],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return "unavailable", "unknown"
    return commit or "unavailable", "dirty" if status else "clean"


@pytest.fixture(autouse=True)
def record_evaluation_revision(request: pytest.FixtureRequest) -> None:
    """Attach reproducibility metadata only to opt-in evaluation cases."""
    if request.node.get_closest_marker("live_model_evaluation") is None:
        return
    record_property = request.getfixturevalue("record_property")
    revision, working_tree = evaluation_revision()
    record_property("git_revision", revision)
    record_property("git_working_tree", working_tree)
    record_property(
        "requested_provider", request.config.getoption("--evaluation-provider")
    )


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
        help="approve sending synthetic cases to the selected model",
    )
    parser.addoption(
        "--evaluation-provider",
        choices=("cloud", "cloudflare", "openrouter", "ollama"),
        default="cloud",
        help="select a provider for the enabled synthetic evaluation",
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
def model_settings(
    request: pytest.FixtureRequest,
) -> tuple[OpenRouterSettings, CloudflareSettings, OllamaSettings | None]:
    return evaluation_model_settings(
        request.config.getoption("--evaluation-provider")
    )


def evaluation_model_settings(
    provider: str,
) -> tuple[OpenRouterSettings, CloudflareSettings, OllamaSettings | None]:
    """Select a single evaluation route without contacting a provider."""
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
    if provider == "ollama":
        model = os.getenv("CAREERSIGNAL_EVALUATION_OLLAMA_MODEL", "").strip()
        if not model:
            pytest.fail("Set CAREERSIGNAL_EVALUATION_OLLAMA_MODEL first")
        return (
            OpenRouterSettings("", ""),
            CloudflareSettings("", ""),
            configured_ollama(os.environ, model),
        )
    if provider == "cloudflare":
        api_key = ""
        if not cloudflare.enabled:
            pytest.fail("Configure Cloudflare Workers AI first")
    if provider == "openrouter":
        cloudflare = CloudflareSettings("", "")
        if not api_key:
            pytest.fail("Configure OpenRouter first")
    if not api_key and not cloudflare.enabled:
        pytest.fail("Configure Cloudflare Workers AI or OpenRouter first")
    return (
        OpenRouterSettings(
            api_key=api_key,
            model=os.getenv("CAREERSIGNAL_OPENROUTER_MODEL", "").strip(),
            cloud_enabled=bool(api_key),
        ),
        cloudflare,
        None,
    )


@pytest.fixture(scope="module")
def model_client() -> Iterator[httpx.Client]:
    with httpx.Client(follow_redirects=False, timeout=30) as client:
        yield client
