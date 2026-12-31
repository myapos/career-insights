"""Exercise the local launcher with deterministic process doubles."""

import os
import shutil
import signal
import subprocess
from pathlib import Path
from time import monotonic, sleep

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "start-dev.sh"


@pytest.fixture
def launcher(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    script = scripts / "start-dev.sh"
    shutil.copy(SCRIPT, script)
    (tmp_path / ".env").touch()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    commands = {
        "docker": """\
case " $* " in
  *" -p career-signal-langfuse "*)
    printf '%s\\n' "$*" > "$TEST_DIR/langfuse-args"
    [ "${FAIL_LANGFUSE:-0}" = 0 ] || exit 6
    if [ "${HOLD_LANGFUSE:-0}" = 1 ]; then
      trap 'touch "$TEST_DIR/langfuse-stopped"; exit 0' TERM
      touch "$TEST_DIR/langfuse-waiting"
      while :; do sleep 0.1; done
    fi
    touch "$TEST_DIR/langfuse-done"
    exit 0
    ;;
esac
printf '%s\\n' "$*" > "$TEST_DIR/docker-args"
while [ ! -e "$TEST_DIR/api-started" ] || [ ! -e "$TEST_DIR/web-started" ]; do
  sleep 0.05
done
[ "${FAIL_DOCKER:-0}" = 0 ] || exit 7
touch "$TEST_DIR/docker-done"
""",
        "uv": """\
case " $* " in
  *" db-health ")
    [ -e "$TEST_DIR/docker-done" ] || exit 9
    touch "$TEST_DIR/health-checked"
    exit "${FAIL_HEALTH:-0}"
    ;;
esac
touch "$TEST_DIR/api-started"
[ "${FAIL_API:-0}" = 0 ] || exit 8
trap 'touch "$TEST_DIR/api-stopped"; exit 0' TERM
while :; do sleep 0.1; done
""",
        "npm": """\
touch "$TEST_DIR/web-started"
trap 'touch "$TEST_DIR/web-stopped"; exit 0' TERM
while :; do sleep 0.1; done
""",
    }
    for name, body in commands.items():
        executable = bin_dir / name
        executable.write_text("#!/bin/sh\n" + body)
        executable.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "TEST_DIR": str(tmp_path),
    }
    return script, env


def wait_for_file(path: Path, process: subprocess.Popen[str]) -> None:
    deadline = monotonic() + 10
    while monotonic() < deadline:
        if path.exists():
            return
        if process.poll() is not None:
            break
        sleep(0.05)
    pytest.fail(f"{path.name} was not created before the launcher exited")


def test_starts_concurrently_and_stops_children(
    launcher: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    script, env = launcher
    process = subprocess.Popen(
        ["bash", str(script), "careersignal-smoke"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        wait_for_file(tmp_path / "health-checked", process)
        process.send_signal(signal.SIGINT)
        _, stderr = process.communicate(timeout=10)
        assert process.returncode == 130, stderr
        assert (tmp_path / "api-stopped").exists()
        assert (tmp_path / "web-stopped").exists()
        assert (tmp_path / "docker-args").read_text().strip() == (
            "compose -p careersignal-smoke up -d --wait --wait-timeout 60 "
            "db meta studio"
        )
        assert not (tmp_path / "langfuse-args").exists()
    finally:
        if process.poll() is None:
            process.terminate()
            process.communicate(timeout=10)


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        ("FAIL_DOCKER", "Database services failed to start"),
        ("FAIL_HEALTH", "Database is not ready"),
    ],
)
def test_startup_failures_stop_servers(
    launcher: tuple[Path, dict[str, str]],
    tmp_path: Path,
    failure: str,
    message: str,
) -> None:
    script, env = launcher
    result = subprocess.run(
        ["bash", str(script)],
        env={**env, failure: "1"},
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode != 0
    assert message in result.stderr
    assert (tmp_path / "api-stopped").exists()
    assert (tmp_path / "web-stopped").exists()
    assert (tmp_path / "docker-args").read_text().startswith("compose up ")


def test_api_failure_is_reported(
    launcher: tuple[Path, dict[str, str]],
) -> None:
    script, env = launcher
    result = subprocess.run(
        ["bash", str(script)],
        env={**env, "FAIL_API": "1"},
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 8
    assert "api server exited (status 8)" in result.stderr


def test_should_start_optional_langfuse_in_separate_project(
    launcher: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    script, env = launcher
    langfuse_dir = tmp_path / "langfuse stack"
    langfuse_dir.mkdir()
    (langfuse_dir / "docker-compose.yml").touch()
    (langfuse_dir / ".env").touch()
    output_path = tmp_path / "launcher-output"
    with output_path.open("w") as output:
        process = subprocess.Popen(
            ["bash", str(script), "careersignal-smoke", "--langfuse"],
            env={**env, "CAREERSIGNAL_LANGFUSE_DIR": str(langfuse_dir)},
            stdout=output,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            wait_for_file(tmp_path / "langfuse-done", process)
            wait_for_file(tmp_path / "health-checked", process)
            deadline = monotonic() + 10
            while (
                "Langfuse containers started" not in output_path.read_text()
                and process.poll() is None
                and monotonic() < deadline
            ):
                sleep(0.05)
            assert "Langfuse containers started" in output_path.read_text()
            process.send_signal(signal.SIGINT)
            _, stderr = process.communicate(timeout=10)
            assert process.returncode == 130, stderr
            assert (tmp_path / "langfuse-args").read_text().strip() == (
                f"compose --project-directory {langfuse_dir} "
                f"-f {langfuse_dir}/docker-compose.yml "
                "-p career-signal-langfuse up -d --wait --wait-timeout 180"
            )
            assert (
                (tmp_path / "docker-args")
                .read_text()
                .startswith("compose -p careersignal-smoke up ")
            )
        finally:
            if process.poll() is None:
                process.terminate()
                process.communicate(timeout=10)


@pytest.mark.parametrize("failure", ["missing", "compose"])
def test_should_keep_careersignal_running_if_langfuse_fails(
    launcher: tuple[Path, dict[str, str]], tmp_path: Path, failure: str
) -> None:
    script, env = launcher
    langfuse_dir = tmp_path / "langfuse"
    langfuse_dir.mkdir()
    if failure == "compose":
        (langfuse_dir / "docker-compose.yml").touch()
        (langfuse_dir / ".env").touch()
    process = subprocess.Popen(
        ["bash", str(script), "--langfuse"],
        env={
            **env,
            "CAREERSIGNAL_LANGFUSE_DIR": str(langfuse_dir),
            "FAIL_LANGFUSE": "1",
        },
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        wait_for_file(tmp_path / "health-checked", process)
        sleep(1.2)
        assert process.poll() is None
        process.send_signal(signal.SIGINT)
        _, stderr = process.communicate(timeout=10)
        assert process.returncode == 130, stderr
        if failure == "missing":
            assert "Langfuse not started" in stderr
            assert not (tmp_path / "langfuse-args").exists()
        else:
            assert "Langfuse failed to start (status 6)" in stderr
        assert (tmp_path / "api-stopped").exists()
        assert (tmp_path / "web-stopped").exists()
    finally:
        if process.poll() is None:
            process.terminate()
            process.communicate(timeout=10)


def test_should_stop_pending_langfuse_start_command_on_exit(
    launcher: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    script, env = launcher
    langfuse_dir = tmp_path / "langfuse"
    langfuse_dir.mkdir()
    (langfuse_dir / "docker-compose.yml").touch()
    (langfuse_dir / ".env").touch()
    process = subprocess.Popen(
        ["bash", str(script), "--langfuse"],
        env={
            **env,
            "CAREERSIGNAL_LANGFUSE_DIR": str(langfuse_dir),
            "HOLD_LANGFUSE": "1",
        },
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        wait_for_file(tmp_path / "langfuse-waiting", process)
        wait_for_file(tmp_path / "health-checked", process)
        process.send_signal(signal.SIGINT)
        _, stderr = process.communicate(timeout=10)
        assert process.returncode == 130, stderr
        assert (tmp_path / "langfuse-stopped").exists()
    finally:
        if process.poll() is None:
            process.terminate()
            process.communicate(timeout=10)


@pytest.mark.parametrize("args", [["--unknown"], ["--langfuse", "--langfuse"]])
def test_should_reject_invalid_launcher_options(
    launcher: tuple[Path, dict[str, str]], args: list[str]
) -> None:
    script, env = launcher
    result = subprocess.run(
        ["bash", str(script), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 2
    assert "Usage:" in result.stderr
