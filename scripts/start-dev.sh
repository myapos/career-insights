#!/usr/bin/env bash
set -u

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." || exit 1

usage() {
  printf 'Usage: %s [--debug-api] [--langfuse] [compose-project-name]\n' "$0" >&2
  exit 2
}

start_langfuse=false
debug_api=false
project_name=
for arg in "$@"; do
  case "$arg" in
    --debug-api)
      [[ $debug_api == false ]] || usage
      debug_api=true
      ;;
    --langfuse)
      [[ $start_langfuse == false ]] || usage
      start_langfuse=true
      ;;
    ""|-*) usage ;;
    *)
      [[ -z $project_name ]] || usage
      project_name=$arg
      ;;
  esac
done

for command in docker uv npm; do
  if ! command -v "$command" >/dev/null 2>&1; then
    printf 'Missing required command: %s\n' "$command" >&2
    exit 1
  fi
done
if [[ ! -f .env ]]; then
  printf 'Missing .env; follow the local database setup in README.md.\n' >&2
  exit 1
fi

compose=(docker compose)
if [[ -n $project_name ]]; then
  compose+=(-p "$project_name")
fi

set -m
pids=()
forget_pid() {
  local pid
  local remaining=()
  for pid in "${pids[@]}"; do
    [[ $pid == "$1" ]] || remaining+=("$pid")
  done
  pids=("${remaining[@]}")
}
cleanup() {
  local pid
  trap - EXIT INT TERM
  for pid in "${pids[@]}"; do
    if kill -0 "$pid" 2>/dev/null; then
      kill -TERM -- "-$pid" 2>/dev/null || true
    fi
  done
  for pid in "${pids[@]}"; do
    wait "$pid" 2>/dev/null || true
  done
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

if [[ $debug_api == true ]]; then
  printf 'Starting database, debug API, and web server. The API will pause at breakpoint() calls.\n'
else
  printf 'Starting database, API, and web server. Press Ctrl+C to stop the API and web server.\n'
fi
"${compose[@]}" up -d --wait --wait-timeout 60 db meta studio &
db_pid=$!
pids+=("$db_pid")
api_command=(uv run --env-file .env --no-sync)
if [[ $debug_api == true ]]; then
  # Keep Uvicorn startup interactive; breakpoint() opens pdb only at the
  # application locations being inspected, rather than at Uvicorn's imports.
  api_command+=(uvicorn careersignal.api:app)
else
  api_command+=(uvicorn careersignal.api:app --reload --reload-dir src)
fi
if [[ $debug_api == true ]]; then
  api_pid=
else
  "${api_command[@]}" --host 127.0.0.1 &
  api_pid=$!
  pids+=("$api_pid")
fi
npm --prefix web run dev -- --strictPort &
web_pid=$!
pids+=("$web_pid")

langfuse_pid=
if [[ $start_langfuse == true ]]; then
  langfuse_dir=${CAREERSIGNAL_LANGFUSE_DIR:-"$PWD/../career-signal-langfuse"}
  if [[ ! -f $langfuse_dir/docker-compose.yml || ! -f $langfuse_dir/.env ]]; then
    printf 'Langfuse not started: expected docker-compose.yml and .env in %s. See docs/api-setup.md.\n' "$langfuse_dir" >&2
  else
    printf 'Starting optional Langfuse stack; CareerSignal will continue if it fails.\n'
    docker compose --project-directory "$langfuse_dir" \
      -f "$langfuse_dir/docker-compose.yml" -p career-signal-langfuse \
      up -d --wait --wait-timeout 180 &
    langfuse_pid=$!
    pids+=("$langfuse_pid")
  fi
fi

if [[ $debug_api == true ]]; then
  wait "$db_pid"
  status=$?
  forget_pid "$db_pid"
  if (( status != 0 )); then
    printf 'Database services failed to start (status %s).\n' "$status" >&2
    exit "$status"
  fi
  db_pid=
  if ! uv run --env-file .env --no-sync python -m careersignal db-health; then
    printf 'Database is not ready. Check the selected project, .env, and migrations in README.md.\n' >&2
    exit 1
  fi
  printf 'Database is ready. API debugging is active: http://127.0.0.1:8000/docs  Web: http://127.0.0.1:5173/\n'
  "${api_command[@]}" --host 127.0.0.1
  exit $?
fi

while true; do
  for service in api web; do
    if [[ $service == api ]]; then
      pid=$api_pid
    else
      pid=$web_pid
    fi
    if ! kill -0 "$pid" 2>/dev/null; then
      wait "$pid"
      status=$?
      printf '%s server exited (status %s).\n' "$service" "$status" >&2
      if (( status == 0 )); then
        exit 1
      fi
      exit "$status"
    fi
  done

  if [[ -n $db_pid ]] && ! kill -0 "$db_pid" 2>/dev/null; then
    wait "$db_pid"
    status=$?
    forget_pid "$db_pid"
    if (( status != 0 )); then
      printf 'Database services failed to start (status %s).\n' "$status" >&2
      exit "$status"
    fi
    db_pid=
    if ! uv run --env-file .env --no-sync python -m careersignal db-health; then
      printf 'Database is not ready. Check the selected project, .env, and migrations in README.md.\n' >&2
      exit 1
    fi
    printf 'Database is ready. API: http://127.0.0.1:8000/docs  Web: http://127.0.0.1:5173/  Studio: http://127.0.0.1:55300/\n'
  fi
  if [[ -n $langfuse_pid ]] && ! kill -0 "$langfuse_pid" 2>/dev/null; then
    wait "$langfuse_pid"
    status=$?
    forget_pid "$langfuse_pid"
    langfuse_pid=
    if (( status != 0 )); then
      printf 'Langfuse failed to start (status %s); CareerSignal remains available. See docs/api-setup.md.\n' "$status" >&2
    else
      printf 'Langfuse containers started. UI: http://127.0.0.1:3000/ (it may still be initializing).\n'
    fi
  fi
  sleep 1
done
