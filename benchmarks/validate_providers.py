"""Approval-gated company research benchmark; dry-run unless --live is set."""

import argparse
import json
import os
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

ROOT = Path(__file__).resolve().parent
COMPANIES = ROOT / "companies.json"
RESULTS = ROOT / "results.json"
REPORT = ROOT / "report.md"
ENV_FILE = ROOT.parent / ".env"
MAX_RESPONSE_BYTES = 2_000_000
TEMPLATES = (
    "{company} overview products",
    "{company} recent news 2026",
    "{company} engineering blog OR technology",
    "{company} company values careers",
)
ENDPOINTS = {
    "tavily": "https://api.tavily.com",
    "exa": "https://api.exa.ai",
}
EXPECTED_COMPANIES = {
    "stripe.com": ("Stripe", "large"),
    "shopify.com": ("Shopify", "large"),
    "atlassian.com": ("Atlassian", "large"),
    "linear.app": ("Linear", "mid-market"),
    "posthog.com": ("PostHog", "mid-market"),
    "retool.com": ("Retool", "mid-market"),
    "supabase.com": ("Supabase", "mid-market"),
    "basecamp.com": ("Basecamp", "small"),
    "buttondown.com": ("Buttondown", "small"),
    "tuple.app": ("Tuple", "small"),
}


class BenchmarkError(Exception):
    """A safe, non-sensitive benchmark failure."""


def load_companies(path: Path = COMPANIES) -> list[dict[str, str]]:
    try:
        companies = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise BenchmarkError("Unable to load the company fixture.") from exc
    if not isinstance(companies, list) or len(companies) != 10:
        raise BenchmarkError("The company fixture must contain 10 companies.")
    seen: set[str] = set()
    for company in companies:
        if not isinstance(company, dict) or set(company) != {
            "name",
            "domain",
            "category",
        }:
            raise BenchmarkError("Invalid company fixture entry.")
        name, domain, category = (
            company["name"],
            company["domain"],
            company["category"],
        )
        if (
            not isinstance(name, str)
            or not name.strip()
            or not isinstance(domain, str)
            or not domain
            or any(
                c not in "abcdefghijklmnopqrstuvwxyz0123456789-."
                for c in domain
            )
            or not isinstance(category, str)
            or category not in {"large", "mid-market", "small"}
            or domain in seen
            or EXPECTED_COMPANIES.get(domain) != (name, category)
        ):
            raise BenchmarkError("Invalid company fixture entry.")
        seen.add(domain)
    if (
        sum(c["category"] == "large" for c in companies) != 3
        or sum(c["category"] == "mid-market" for c in companies) != 4
        or sum(c["category"] == "small" for c in companies) != 3
    ):
        raise BenchmarkError("The fixture must have 3/4/3 company categories.")
    return companies


def load_keys(path: Path = ENV_FILE) -> dict[str, str]:
    keys: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as exc:
        raise BenchmarkError("Unable to read .env.") from exc
    for line in lines:
        line = line.strip()
        if line.startswith("export "):
            line = line[7:].lstrip()
        name, separator, value = line.partition("=")
        name = name.strip()
        if separator and name in {"TAVILY_API_KEY", "EXA_API_KEY"}:
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            keys[name] = value
    if not all(keys.get(name) for name in ("TAVILY_API_KEY", "EXA_API_KEY")):
        raise BenchmarkError("Both benchmark API keys must be set in .env.")
    return {"tavily": keys["TAVILY_API_KEY"], "exa": keys["EXA_API_KEY"]}


def official_url(url: str, domain: str) -> bool:
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        return (
            parts.scheme == "https"
            and parts.username is None
            and parts.password is None
            and parts.port in (None, 443)
            and (host == domain or host.endswith("." + domain))
        )
    except ValueError:
        return False


def search_request(provider: str, query: str) -> dict[str, Any]:
    if provider == "tavily":
        return {
            "query": query,
            "search_depth": "basic",
            "max_results": 5,
            "include_raw_content": False,
            "include_answer": False,
            "auto_parameters": False,
        }
    if provider == "exa":
        return {"query": query, "type": "auto", "numResults": 5}
    raise BenchmarkError("Unknown provider.")


def extraction_request(provider: str, urls: list[str]) -> dict[str, Any]:
    if not 1 <= len(urls) <= 3 or len(set(urls)) != len(urls):
        raise BenchmarkError("Extraction requires one to three distinct URLs.")
    if provider == "tavily":
        return {"urls": urls, "extract_depth": "basic", "include_usage": True}
    if provider == "exa":
        return {"urls": urls, "text": True, "livecrawl": "fallback"}
    raise BenchmarkError("Unknown provider.")


def post_json(
    client: httpx.Client,
    provider: str,
    endpoint: str,
    key: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    headers = (
        {"Authorization": f"Bearer {key}"}
        if provider == "tavily"
        else {"x-api-key": key}
    )
    try:
        with client.stream(
            "POST",
            ENDPOINTS[provider] + endpoint,
            headers=headers,
            json=payload,
        ) as response:
            if not 200 <= response.status_code < 300:
                raise BenchmarkError(
                    f"{provider} returned HTTP {response.status_code}."
                )
            chunks = bytearray()
            for chunk in response.iter_bytes():
                chunks.extend(chunk)
                if len(chunks) > MAX_RESPONSE_BYTES:
                    raise BenchmarkError(f"{provider} response too large.")
        body = json.loads(chunks)
    except httpx.HTTPError as exc:
        raise BenchmarkError(
            f"{provider} request failed; not retrying."
        ) from exc
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise BenchmarkError(f"{provider} returned malformed JSON.") from exc
    if not isinstance(body, dict):
        raise BenchmarkError(f"{provider} returned an invalid response.")
    return body


def search_results(
    provider: str, body: dict[str, Any]
) -> list[dict[str, Any]]:
    results = body.get("results")
    if not isinstance(results, list) or len(results) > 5:
        raise BenchmarkError(f"{provider} returned invalid search results.")
    if body.get("answer") is not None:
        raise BenchmarkError("Unexpected provider-generated answer.")
    parsed: list[dict[str, Any]] = []
    for item in results:
        if not isinstance(item, dict):
            raise BenchmarkError("Invalid search result.")
        url, title = item.get("url"), item.get("title")
        if not isinstance(url, str) or not isinstance(title, str):
            raise BenchmarkError("Search result is missing a title or URL.")
        if any(ord(char) < 32 or ord(char) == 127 for char in url):
            raise BenchmarkError("Search result contains an invalid URL.")
        if item.get("raw_content") or item.get("text"):
            raise BenchmarkError("Unexpected full text in search results.")
        if provider == "exa" and any(
            item.get(field) for field in ("content", "highlights", "summary")
        ):
            raise BenchmarkError("Unexpected content in Exa search results.")
        snippet = item.get("content") if provider == "tavily" else None
        if snippet is not None and not isinstance(snippet, str):
            raise BenchmarkError("Invalid search snippet.")
        parsed.append(
            {
                "url": url,
                "title": title,
                "snippet_length": len(snippet)
                if snippet is not None
                else None,
                "preview": snippet,
            }
        )
    return parsed


def extraction_lengths(
    provider: str, body: dict[str, Any], approved: list[str]
) -> list[dict[str, Any]]:
    results = body.get("results")
    if not isinstance(results, list):
        raise BenchmarkError("Invalid extraction response.")
    lengths: dict[str, int] = {}
    for item in results:
        if not isinstance(item, dict):
            raise BenchmarkError("Invalid extraction result.")
        url = item.get("url")
        text = item.get("raw_content" if provider == "tavily" else "text")
        if (
            not isinstance(url, str)
            or url not in approved
            or url in lengths
            or not isinstance(text, str)
        ):
            raise BenchmarkError("Extraction returned an unapproved result.")
        lengths[url] = len(text)
    return [
        {
            "url": url,
            "text_length": lengths.get(url),
            "success": url in lengths,
        }
        for url in approved
    ]


def write_private(path: Path, text: str) -> None:
    if path.is_symlink():
        raise BenchmarkError("Benchmark output cannot be a symbolic link.")
    temporary: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=ROOT, delete=False
        ) as handle:
            temporary = handle.name
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except OSError as exc:
        if temporary is not None and os.path.exists(temporary):
            os.unlink(temporary)
        raise BenchmarkError(
            "Unable to write private benchmark output."
        ) from exc


def save(state: dict[str, Any]) -> None:
    write_private(RESULTS, json.dumps(state, indent=2) + "\n")


def load_state() -> dict[str, Any]:
    if RESULTS.is_symlink():
        raise BenchmarkError("Benchmark results cannot be a symbolic link.")
    if not RESULTS.exists():
        return {"version": 1, "sessions": {}}
    try:
        state = json.loads(RESULTS.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise BenchmarkError("Unable to read benchmark results.") from exc
    if (
        not isinstance(state, dict)
        or state.get("version") != 1
        or not isinstance(state.get("sessions"), dict)
    ):
        raise BenchmarkError("Invalid benchmark results.")
    return state


def approve(message: str) -> bool:
    print(message)
    while True:
        try:
            answer = input("Type 'yes' to approve or 'no' to decline: ")
        except EOFError as exc:
            raise BenchmarkError(
                "Approval requires an interactive terminal."
            ) from exc
        answer = answer.strip().casefold()
        if answer == "yes":
            return True
        if answer == "no":
            return False
        print("Please enter 'yes' or 'no'.")


def write_report(state: dict[str, Any]) -> None:
    lines = [
        "# Private company research benchmark",
        "",
        "Each provider/company pair is an independent session. Company sizes "
        "and source identity have not been independently verified.",
        "Off-domain results are not necessarily noise. Costs are estimates "
        "before free allowances; Tavily extraction is billed in groups.",
        "Exa metadata-only searches do not provide snippet lengths.",
        "",
        "| Company | Provider | Official hit | Off-domain / results | "
        "Avg snippet chars | Avg extracted chars | Extraction | "
        "Est. credits | Est. USD |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for session in state["sessions"].values():
        searches = session.get("searches", [])
        found = {
            result["url"]: result
            for search in searches
            if search.get("status") == "completed"
            for result in search["results"]
        }
        official = sum(official_url(url, session["domain"]) for url in found)
        snippets = [
            item["snippet_length"]
            for item in found.values()
            if item["snippet_length"] is not None
        ]
        extracted = session.get("extraction", {}).get("results", [])
        lengths = [
            item["text_length"] for item in extracted if item["success"]
        ]
        searches_done = sum(s.get("status") == "completed" for s in searches)
        if session["provider"] == "tavily":
            billed_credits = searches_done + (len(lengths) + 4) // 5
            credits = f"{billed_credits:.2f}"
            dollars = f"{billed_credits * 0.008:.4f}"
        else:
            credits = "n/a"
            dollars = f"{searches_done * 0.007 + len(lengths) * 0.001:.4f}"
        snippet_avg = (
            f"{sum(snippets) / len(snippets):.0f}" if snippets else "n/a"
        )
        text_avg = f"{sum(lengths) / len(lengths):.0f}" if lengths else "n/a"
        extraction_status = session.get("extraction", {}).get(
            "status", "pending"
        )
        lines.append(
            f"| {session['company']} | {session['provider']} | "
            f"{'yes' if official else 'no'} | {len(found) - official}/"
            f"{len(found)} | {snippet_avg} | {text_avg} | "
            f"{extraction_status} | {credits} | {dollars} |"
        )
    lines.append("")
    for provider in ("tavily", "exa"):
        sessions = [
            session
            for session in state["sessions"].values()
            if session["provider"] == provider
        ]
        hits = sum(
            any(
                official_url(result["url"], session["domain"])
                for search in session["searches"]
                if search.get("status") == "completed"
                for result in search["results"]
            )
            for session in sessions
        )
        lines.append(
            f"{provider} official-domain hits: {hits}/{len(sessions)}"
        )
    lines.append("")
    write_private(REPORT, "\n".join(lines))


def run_benchmark(
    client: httpx.Client,
    state: dict[str, Any],
    companies: list[dict[str, str]],
    keys: dict[str, str],
) -> None:
    sessions = []
    previews: dict[tuple[str, str], str] = {}
    for company in companies:
        for provider, key in keys.items():
            session_id = f"{provider}:{company['domain']}"
            session = state["sessions"].setdefault(
                session_id,
                {
                    "company": company["name"],
                    "domain": company["domain"],
                    "provider": provider,
                    "searches": [],
                },
            )
            queries = [
                item.format(company=company["name"]) for item in TEMPLATES
            ]
            existing = session["searches"]
            if len(existing) > 4 or any(
                entry.get("query") != queries[index]
                or entry.get("status") != "completed"
                for index, entry in enumerate(existing)
            ):
                raise BenchmarkError(
                    "An earlier search has an uncertain outcome; "
                    "do not retry it."
                )
            previous = session.get("extraction")
            if previous and previous.get("status") not in {
                "completed",
                "skipped",
            }:
                raise BenchmarkError(
                    "An earlier extraction has an uncertain outcome; "
                    "do not retry it."
                )
            remaining = queries[len(existing) :]
            if previous and remaining:
                raise BenchmarkError(
                    "An extraction exists before all searches completed."
                )
            sessions.append((company, provider, key, session, remaining))

    pending = [item for item in sessions if item[4]]
    if pending:
        print("\nProposed searches:")
        for company, provider, _, _, remaining in pending:
            print(f"\n{company['name']} / {provider}:")
            for query in remaining:
                print(f"  {query}")
        if not approve(
            "These searches send the exact queries above and return "
            "titles, URLs and (for Tavily) snippets."
        ):
            raise BenchmarkError("Search approval declined.")

    for company, provider, key, session, remaining in pending:
        for query in remaining:
            record: dict[str, Any] = {"query": query, "status": "started"}
            session["searches"].append(record)
            save(state)
            body = post_json(
                client,
                provider,
                "/search",
                key,
                search_request(provider, query),
            )
            parsed = search_results(provider, body)
            for result in parsed:
                preview = result.pop("preview")
                if preview is not None:
                    previews[
                        (f"{provider}:{company['domain']}", result["url"])
                    ] = preview[:400]
            record["results"] = parsed
            record["status"] = "completed"
            del body
            save(state)

    extractions = []
    for company, provider, key, session, _ in sessions:
        if session.get("extraction"):
            continue
        candidates: dict[str, str] = {}
        for entry in session["searches"]:
            for result in entry["results"]:
                url = result["url"]
                if official_url(url, company["domain"]):
                    candidates.setdefault(url, result["title"])
        selected = list(candidates)[:3]
        if not selected:
            print(f"{company['name']} / {provider}: no official URLs found.")
            session["extraction"] = {
                "status": "skipped",
                "reason": "no_official_urls",
                "results": [],
            }
            save(state)
            continue
        extractions.append(
            (company, provider, key, session, selected, candidates)
        )

    if not extractions:
        return
    print("\nProposed official URLs:")
    for company, provider, _, _, selected, candidates in extractions:
        print(f"\n{company['name']} / {provider}:")
        for url in selected:
            title = "".join(
                char if char.isprintable() else " " for char in candidates[url]
            )
            print(f"  {url}\n    Title: {title[:400]}")
            preview = previews.get((f"{provider}:{company['domain']}", url))
            if preview:
                preview = "".join(
                    char if char.isprintable() else " " for char in preview
                )
                print(f"    Snippet: {preview[:400]}")
            else:
                print("    Snippet unavailable.")
    if not approve(
        "The providers will retrieve text for exactly the URLs above, "
        "including any with unavailable snippets. Text is used only for "
        "length measurement and is not saved."
    ):
        raise BenchmarkError("Extraction approval declined.")

    for _, provider, key, session, selected, _ in extractions:
        session["extraction"] = {
            "status": "started",
            "approved_urls": selected,
        }
        save(state)
        endpoint = "/extract" if provider == "tavily" else "/contents"
        body = post_json(
            client,
            provider,
            endpoint,
            key,
            extraction_request(provider, selected),
        )
        lengths = extraction_lengths(provider, body, selected)
        del body
        session["extraction"] = {"status": "completed", "results": lengths}
        save(state)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live",
        action="store_true",
        help="enable individually approved calls",
    )
    args = parser.parse_args()
    try:
        companies = load_companies()
        if not args.live:
            print("Dry run: no credentials loaded, network calls, or reports.")
            for company in companies:
                print(f"{company['name']} ({company['domain']}):")
                for template in TEMPLATES:
                    print(f"  {template.format(company=company['name'])}")
            return 0
        keys = load_keys()
        lock_path = ROOT / ".validate-providers.lock"
        try:
            lock_fd = os.open(
                lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600
            )
        except OSError as exc:
            raise BenchmarkError("Another run or stale lock exists.") from exc
        try:
            os.close(lock_fd)
            state = load_state()
            with httpx.Client(
                timeout=30.0, follow_redirects=False, trust_env=False
            ) as client:
                try:
                    run_benchmark(client, state, companies, keys)
                finally:
                    write_report(state)
        finally:
            lock_path.unlink()
    except (BenchmarkError, OSError) as exc:
        print(f"Benchmark stopped: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
