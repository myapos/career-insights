"""Local Langfuse trace candidate preview and settings persistence."""

from __future__ import annotations

import os
import re
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Mapping, cast
from urllib.parse import urlsplit

import httpx
from psycopg import Connection

Database = Connection[tuple[object, ...]]
RetentionStatus = Literal["dry_run", "requested", "verified", "failed"]
_PAGE_LIMIT = 1000
_MAX_PAGES = 1000
_RETENTION_LOCK = (0x43534947, 16)


class RetentionUnavailable(Exception):
    """The local retention preview cannot be performed safely."""


class RetentionBusy(Exception):
    """A retention operation is using the current operator preferences."""


def acquire_retention_lock(database: Database) -> bool:
    """Try to serialize a retention operation across API processes."""
    lock = database.execute(
        "SELECT pg_try_advisory_lock(%s, %s)", _RETENTION_LOCK
    ).fetchone()
    return bool(lock and lock[0] is True)


def release_retention_lock(database: Database) -> None:
    database.execute("SELECT pg_advisory_unlock(%s, %s)", _RETENTION_LOCK)


def get_retention(database: Database) -> tuple[bool, int]:
    """Return installation-wide operator preferences with safe defaults."""
    row = database.execute(
        "SELECT enabled, retention_days FROM "
        "careersignal.observability_retention WHERE singleton = true"
    ).fetchone()
    return (bool(row[0]), int(row[1])) if row else (False, 30)  # type: ignore[call-overload]


def save_retention(database: Database, enabled: bool, days: int) -> None:
    """Save the operator's installation-wide preferences."""
    lock = database.execute(
        "SELECT pg_try_advisory_xact_lock(%s, %s)", _RETENTION_LOCK
    ).fetchone()
    if not lock or lock[0] is not True:
        raise RetentionBusy(
            "A trace preview is running; retry after it finishes."
        )
    database.execute(
        """INSERT INTO careersignal.observability_retention
           (singleton, enabled, retention_days) VALUES (true, %s, %s)
           ON CONFLICT (singleton) DO UPDATE SET enabled = EXCLUDED.enabled,
             retention_days = EXCLUDED.retention_days, updated_at = now()""",
        (enabled, days),
    )


def get_retention_status(
    database: Database,
) -> tuple[datetime | None, RetentionStatus | None, int | None]:
    row = database.execute(
        "SELECT last_run_at, last_status, last_count FROM "
        "careersignal.observability_retention WHERE singleton = true"
    ).fetchone()
    if row is None:
        return None, None, None
    last_run_at = row[0] if isinstance(row[0], datetime) else None
    status = (
        cast(RetentionStatus, row[1])
        if row[1] in {"dry_run", "requested", "verified", "failed"}
        else None
    )
    count = row[2] if isinstance(row[2], int) else None
    return last_run_at, status, count


def record_retention_status(
    database: Database, status: RetentionStatus, count: int
) -> None:
    database.execute(
        """INSERT INTO careersignal.observability_retention
           (singleton, last_run_at, last_status, last_count)
           VALUES (true, now(), %s, %s)
           ON CONFLICT (singleton) DO UPDATE SET
             last_run_at = EXCLUDED.last_run_at,
             last_status = EXCLUDED.last_status,
             last_count = EXCLUDED.last_count""",
        (status, count),
    )


def _configuration(environ: Mapping[str, str]) -> tuple[str, str, str]:
    base = environ.get("CAREERSIGNAL_LANGFUSE_BASE_URL", "").strip()
    public = environ.get("CAREERSIGNAL_LANGFUSE_PUBLIC_KEY", "").strip()
    secret = environ.get("CAREERSIGNAL_LANGFUSE_SECRET_KEY", "").strip()
    try:
        parsed = urlsplit(base)
        port = parsed.port
        if (
            parsed.scheme not in {"http", "https"}
            or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
            or port is not None
            and not 1 <= port <= 65535
            or not public
            or not secret
            or environ.get(
                "CAREERSIGNAL_LANGFUSE_DEDICATED_PROJECT_CONFIRMED", ""
            )
            .strip()
            .casefold()
            != "true"
        ):
            raise ValueError
    except ValueError as error:
        raise RetentionUnavailable(
            "Local Langfuse configuration unavailable"
        ) from error
    return base.rstrip("/"), public, secret


def _expired_trace_ids(
    days: int,
    *,
    now: datetime,
    client: httpx.Client,
    environ: Mapping[str, str],
) -> set[str]:
    """Enumerate matching root-observation candidates, not a full inventory."""
    if not 3 <= days <= 3650 or now.utcoffset() is None:
        raise RetentionUnavailable("Invalid retention period")
    base, public, secret = _configuration(environ)
    cutoff = now.astimezone(UTC) - timedelta(days=days)
    params: dict[str, str | int] = {
        "fields": "core,basic",
        "isRootObservation": "true",
        "fromStartTime": "1970-01-01T00:00:00+00:00",
        "toStartTime": cutoff.isoformat(),
        "limit": _PAGE_LIMIT,
    }
    trace_ids: set[str] = set()
    cursors: set[str] = set()
    try:
        for _ in range(_MAX_PAGES):
            response = client.get(
                f"{base}/api/public/v2/observations",
                params=params,
                auth=(public, secret),
                timeout=10,
                follow_redirects=False,
            )
            response.raise_for_status()
            body: Any = response.json()
            if not isinstance(body, dict) or not isinstance(
                body.get("data"), list
            ):
                raise ValueError
            meta = body.get("meta")
            if not isinstance(meta, dict):
                raise ValueError
            for root_record in body["data"]:
                if not isinstance(root_record, dict):
                    raise ValueError
                trace_id = root_record.get("traceId")
                start = root_record.get("startTime")
                end = root_record.get("endTime")
                if (
                    not isinstance(trace_id, str)
                    or re.fullmatch(r"[0-9a-f]{32}", trace_id) is None
                    or not isinstance(start, str)
                    or not isinstance(end, str)
                    or root_record.get("isRootObservation") is not True
                ):
                    raise ValueError
                start_time = datetime.fromisoformat(
                    start.replace("Z", "+00:00")
                )
                end_time = datetime.fromisoformat(end.replace("Z", "+00:00"))
                if (
                    start_time.utcoffset() is None
                    or end_time.utcoffset() is None
                    or start_time >= cutoff
                    or end_time >= cutoff
                    or end_time < start_time
                ):
                    raise ValueError
                trace_ids.add(trace_id)
            cursor = meta.get("cursor")
            if cursor is None:
                return trace_ids
            if not isinstance(cursor, str) or not cursor or cursor in cursors:
                raise ValueError
            cursors.add(cursor)
            params["cursor"] = cursor
    except (httpx.HTTPError, ValueError, TypeError) as error:
        raise RetentionUnavailable(
            "Langfuse retention preview unavailable"
        ) from error
    raise RetentionUnavailable(
        "Langfuse retention enumeration exceeded page limit"
    )


def preview_retention(
    days: int,
    *,
    now: datetime,
    client: httpx.Client,
    environ: Mapping[str, str] | None = None,
) -> int:
    """Count expired trace candidates without deleting or recording content."""
    return len(
        _expired_trace_ids(
            days,
            now=now,
            client=client,
            environ=os.environ if environ is None else environ,
        )
    )
