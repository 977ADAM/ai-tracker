#!/usr/bin/env bash
# Деплой ai-tracker. Запускается в /opt/ai-tracker после git reset;
# вручную: bash deploy/deploy.sh
set -euo pipefail
cd "$(cd "$(dirname "$0")/.." && pwd)"

export AI_TRACKER_ORIGIN="${AI_TRACKER_ORIGIN:-https://dev.coresmart.tech}"
export AI_TRACKER_BASE_PATH="${AI_TRACKER_BASE_PATH-/tracker}"
frontend_url="http://127.0.0.1:3001${AI_TRACKER_BASE_PATH}"

exec 9>.deploy.lock
flock -n 9 || { echo 'Уже идёт другой деплой.' >&2; exit 1; }
test -z "$(git status --porcelain --untracked-files=no)" || {
  echo 'В каталоге есть локальные изменения. Деплой остановлен.' >&2
  exit 1
}

frontend_stopped=false
backend_stopped=false
migration_started=false
finished=false
restore_before_migration() {
  rc=$?
  if [ "$finished" = false ] && [ "$migration_started" = false ]; then
    if [ "$backend_stopped" = true ]; then docker compose start backend || true; fi
    if [ "$frontend_stopped" = true ]; then docker compose start frontend || true; fi
  fi
  if [ "$rc" -ne 0 ] && [ "$migration_started" = true ]; then
    echo 'Деплой упал после начала миграций. База не откатывается автоматически.' >&2
  fi
  exit "$rc"
}
trap restore_before_migration EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP

# The checked-out backend manifest is the application version source.
expected_version="$(sed -n 's/^version = "\(.*\)"$/\1/p' backend/pyproject.toml)"
test -n "$expected_version"

docker compose config --quiet
docker compose build backend frontend

database_query() {
  docker compose exec -T postgres psql -U ai_tracker -d ai-tracker \
    -X -v ON_ERROR_STOP=1 -Atc "$1"
}
legacy_storage="$(database_query "SELECT to_regclass('public.project_measurements') IS NOT NULL")"
prompt_storage="$(database_query "SELECT to_regclass('public.prompt_executions') IS NOT NULL")"
require_idle() {
  if [ "$legacy_storage" = t ] &&
    [ "$(database_query "SELECT count(*) FROM public.project_measurements WHERE status IN ('queued','running')")" != 0 ]; then
    echo 'Есть активные замеры. Повторите деплой после их завершения.' >&2
    exit 1
  fi
  if [ "$prompt_storage" = t ] &&
    [ "$(database_query "SELECT count(*) FROM public.prompt_executions WHERE status IN ('queued','running')")" != 0 ]; then
    echo 'Есть активные выполнения промптов. Повторите деплой после их завершения.' >&2
    exit 1
  fi
}
require_idle

frontend_stopped=true
docker compose stop frontend
require_idle

backend_stopped=true
docker compose stop backend
require_idle
if [ "$legacy_storage" = t ]; then
  # Migration 0019 is irreversible. Capture the quiescent database before it runs.
  backup_dir="${AI_TRACKER_BACKUP_DIR:-$HOME/.local/state/ai-tracker/backups}"
  (
    umask 077
    mkdir -p -- "$backup_dir"
    backup="$(mktemp "$backup_dir/pre-0019-$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX")"
    trap 'rm -f -- "$backup"' EXIT
    docker compose exec -T postgres pg_dump -U ai_tracker -d ai-tracker -Fc >"$backup"
    docker compose exec -T postgres pg_restore --list <"$backup" >/dev/null
    mv -- "$backup" "$backup.dump"
    echo "Резервная копия перед миграцией: $backup.dump"
  )
fi
migration_started=true
docker compose run --rm --no-deps -T migrate < /dev/null
docker compose up -d --no-deps backend frontend

version_matches() {
  curl --fail --silent --show-error --max-time 10 "$1" \
    | docker compose exec -T backend python -c \
      'import json, sys; sys.exit(json.load(sys.stdin) != {"version": sys.argv[1]})' "$expected_version"
}

healthy=false
for _ in $(seq 1 24); do
  if curl --fail --silent --show-error --max-time 10 http://127.0.0.1:8000/api/v1/projects >/dev/null \
    && curl --fail --silent --show-error --max-time 10 "$frontend_url/" >/dev/null \
    && test "$(docker compose exec -T frontend node -p 'require("./package.json").version')" = "$expected_version" \
    && version_matches http://127.0.0.1:8000/api/v1/version \
    && version_matches "$frontend_url/api/v1/version"; then
    healthy=true
    break
  fi
  sleep 5
done
test "$healthy" = true || { echo 'Проверка после деплоя не прошла.' >&2; exit 1; }

finished=true
echo "deploy OK: $(git rev-parse --short HEAD)"
