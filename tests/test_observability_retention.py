"""Offline contracts for the local Langfuse retention preview."""

from datetime import UTC, datetime

import httpx
import pytest

from careersignal.observability_retention import (
    RetentionBusy,
    RetentionUnavailable,
    preview_retention,
)

CONFIG = {
    "CAREERSIGNAL_LANGFUSE_BASE_URL": "http://127.0.0.1:3000",
    "CAREERSIGNAL_LANGFUSE_PUBLIC_KEY": "public",
    "CAREERSIGNAL_LANGFUSE_SECRET_KEY": "secret",
    "CAREERSIGNAL_LANGFUSE_DEDICATED_PROJECT_CONFIRMED": "true",
}
NOW = datetime(2026, 12, 31, tzinfo=UTC)


def test_should_count_expired_root_candidates_over_all_pages() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        data = [
            {
                "traceId": "a" * 32,
                "startTime": "2026-10-01T00:00:00Z",
                "endTime": "2026-10-01T00:01:00Z",
                "isRootObservation": True,
            }
        ]
        if "cursor" not in request.url.params:
            return httpx.Response(
                200, json={"data": [], "meta": {"cursor": "next"}}
            )
        return httpx.Response(
            200, json={"data": data, "meta": {"cursor": None}}
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert (
            preview_retention(30, now=NOW, client=client, environ=CONFIG) == 1
        )
    assert len(seen) == 2
    assert all(request.method == "GET" for request in seen)
    assert seen[0].url.params["fields"] == "core,basic"
    assert seen[0].url.params["fromStartTime"].startswith("1970-01-01")
    assert seen[0].url.params["toStartTime"].startswith("2026-12-01")


@pytest.mark.parametrize(
    "invalid", ["https://example.com", "http://127.0.0.1:3000/path"]
)
def test_should_refuse_nonlocal_or_path_destination(invalid: str) -> None:
    config = {**CONFIG, "CAREERSIGNAL_LANGFUSE_BASE_URL": invalid}
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: pytest.fail("HTTP"))
    ) as client:
        with pytest.raises(RetentionUnavailable):
            preview_retention(30, now=NOW, client=client, environ=config)


def test_should_reject_nonexpired_or_malformed_root_records() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "traceId": "b" * 32,
                        "startTime": "2026-12-20T00:00:00Z",
                        "endTime": "2026-12-20T00:01:00Z",
                        "isRootObservation": True,
                    }
                ],
                "meta": {"cursor": None},
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(RetentionUnavailable):
            preview_retention(30, now=NOW, client=client, environ=CONFIG)


def test_should_refuse_preview_without_dedicated_project_confirmation() -> (
    None
):
    config = {
        **CONFIG,
        "CAREERSIGNAL_LANGFUSE_DEDICATED_PROJECT_CONFIRMED": "false",
    }
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: pytest.fail("HTTP"))
    ) as client:
        with pytest.raises(RetentionUnavailable):
            preview_retention(30, now=NOW, client=client, environ=config)


def test_should_reject_partial_preview_when_later_page_is_malformed() -> None:
    methods: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        methods.append(request.method)
        if "cursor" not in request.url.params:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "traceId": "c" * 32,
                            "startTime": "2026-10-01T00:00:00Z",
                            "endTime": "2026-10-01T00:01:00Z",
                            "isRootObservation": True,
                        }
                    ],
                    "meta": {"cursor": "next"},
                },
            )
        return httpx.Response(
            200,
            json={
                "data": [{"traceId": "not-an-id"}],
                "meta": {"cursor": None},
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(RetentionUnavailable):
            preview_retention(30, now=NOW, client=client, environ=CONFIG)
    assert methods == ["GET", "GET"]


@pytest.mark.parametrize("end", [None, "2026-12-30T00:00:00Z"])
def test_should_reject_unfinished_or_recently_finished_root_candidates(
    end: str | None,
) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "traceId": "d" * 32,
                        "startTime": "2026-10-01T00:00:00Z",
                        "endTime": end,
                        "isRootObservation": True,
                    }
                ],
                "meta": {"cursor": None},
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(RetentionUnavailable):
            preview_retention(30, now=NOW, client=client, environ=CONFIG)


def test_should_reject_policy_changes_while_preview_is_running() -> None:
    from unittest.mock import MagicMock

    from careersignal.observability_retention import save_retention

    database = MagicMock()
    database.execute.return_value.fetchone.return_value = (False,)
    with pytest.raises(RetentionBusy, match="preview is running"):
        save_retention(database, False, 365)
    assert database.execute.call_count == 1
    assert "pg_try_advisory_xact_lock" in database.execute.call_args.args[0]


def test_should_save_policy_when_no_preview_is_running() -> None:
    from unittest.mock import MagicMock

    from careersignal.observability_retention import save_retention

    database = MagicMock()
    database.execute.return_value.fetchone.return_value = (True,)
    save_retention(database, False, 365)
    assert database.execute.call_count == 2
    assert database.execute.call_args.args[1] == (False, 365)


def test_should_report_a_cleanup_policy_conflict() -> None:
    from unittest.mock import MagicMock, patch

    from fastapi import HTTPException

    import careersignal.api as api

    with (
        patch.object(api, "require_csrf"),
        patch.object(api, "require_current_account"),
        patch.object(
            api,
            "save_retention",
            side_effect=RetentionBusy("Trace preview is running."),
        ),
        pytest.raises(HTTPException) as error,
    ):
        api.update_observability_retention(
            api.ObservabilityRetentionSettings(
                enabled=False, retention_days=365
            ),
            MagicMock(),
            MagicMock(),
            MagicMock(),
            "csrf",
        )
    assert error.value.status_code == 409


def test_should_not_preview_while_another_preview_is_running() -> None:
    from unittest.mock import MagicMock, patch

    from fastapi import HTTPException

    import careersignal.api as api

    database = MagicMock()
    database.execute.return_value.fetchone.return_value = (False,)
    with (
        patch.object(api, "require_csrf"),
        patch.object(api, "require_current_account"),
        patch.object(api, "get_retention", return_value=(True, 30)),
        patch.object(api, "preview_retention", return_value=2) as preview,
        pytest.raises(HTTPException) as error,
    ):
        api.preview_observability_retention(
            MagicMock(), MagicMock(), database, "csrf"
        )
    assert error.value.status_code == 409
    preview.assert_not_called()


@pytest.mark.parametrize("fails", [False, True])
def test_should_release_preview_lock_and_commit_status_before_unlock(
    fails: bool,
) -> None:
    from unittest.mock import MagicMock, call, patch

    from fastapi import HTTPException

    import careersignal.api as api

    database = MagicMock()
    database.execute.return_value.fetchone.return_value = (True,)
    with (
        patch.object(api, "require_csrf"),
        patch.object(api, "require_current_account"),
        patch.object(api, "get_retention", return_value=(True, 30)),
        patch.object(
            api,
            "preview_retention",
            side_effect=RetentionUnavailable("unavailable") if fails else None,
            return_value=2,
        ),
        patch.object(api, "record_retention_status") as record,
    ):
        if fails:
            with pytest.raises(HTTPException) as error:
                api.preview_observability_retention(
                    MagicMock(), MagicMock(), database, "csrf"
                )
            assert error.value.status_code == 503
            record.assert_not_called()
        else:
            assert api.preview_observability_retention(
                MagicMock(), MagicMock(), database, "csrf"
            ) == {"eligible_count": 2}
            record.assert_called_once_with(database, "dry_run", 2)

    assert database.commit.call_count == (1 if fails else 2)
    assert "pg_advisory_unlock" in database.execute.call_args.args[0]
    assert database.mock_calls[-2:] == [
        call.commit(),
        call.execute(
            database.execute.call_args.args[0],
            database.execute.call_args.args[1],
        ),
    ]


def test_should_reject_enabling_removed_automatic_deletion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import MagicMock

    from fastapi import HTTPException

    import careersignal.api as api

    monkeypatch.setattr(api, "disable_response_cache", lambda _: None)
    monkeypatch.setattr(api, "require_csrf", lambda *a: None)
    monkeypatch.setattr(api, "require_current_account", lambda *a: None)
    save = MagicMock()
    monkeypatch.setattr(api, "save_retention", save)
    with pytest.raises(HTTPException) as error:
        api.update_observability_retention(
            api.ObservabilityRetentionSettings(
                enabled=True, retention_days=30
            ),
            MagicMock(),
            MagicMock(),
            MagicMock(),
            "csrf",
        )
    assert error.value.status_code == 400
    save.assert_not_called()


def test_should_ignore_an_existing_enabled_flag_in_settings_view(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import MagicMock

    import careersignal.api as api

    monkeypatch.setattr(api, "disable_response_cache", lambda _: None)
    monkeypatch.setattr(api, "require_current_account", lambda *a: None)
    monkeypatch.setattr(api, "get_retention", lambda _: (True, 45))
    monkeypatch.setattr(
        api, "get_retention_status", lambda _: (None, None, None)
    )
    result = api.observability_retention_settings(
        MagicMock(), MagicMock(), MagicMock()
    )
    assert result.enabled is False
    assert result.cleanup_available is False
    assert result.retention_days == 45
