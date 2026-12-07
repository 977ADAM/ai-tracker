#!/usr/bin/env bash
# Run from the deployed Compose directory. The argument is the candidate release checkout.
set -euo pipefail
umask 077
release_dir="${1:?Expected a candidate release checkout}"
exec 9>.deploy.lock
flock -n 9 || { echo 'Уже идёт деплой или пробное обновление.' >&2; exit 1; }

source_id="$(docker compose ps -q postgres --status running)"
test -n "$source_id"
postgres_image="$(docker inspect --format '{{.Image}}' "$source_id")"
name="ai-tracker-rehearsal-$(openssl rand -hex 8)"
password="$(openssl rand -hex 24)"
target_url="postgresql://ai_tracker:$password@$name:5432/ai-tracker"
diagnostics="$(mktemp -d)"
stage='подготовка'
cleanup() {
  local status=$?
  docker rm -fv "$name" >/dev/null 2>&1 || true
  docker network rm "$name" >/dev/null 2>&1 || true
  docker image rm "$name-backend" >/dev/null 2>&1 || true
  if [ "$status" -eq 0 ]; then
    rm -rf -- "$diagnostics"
  else
    echo "Пробное обновление остановлено на этапе «$stage». Подробности на сервере: $diagnostics" >&2
  fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP

stage='сборка бэкенда'
docker build --tag "$name-backend" "$release_dir/backend"
docker network create --internal "$name" >/dev/null
docker run -d --name "$name" --network "$name" \
  -e POSTGRES_USER=ai_tracker \
  -e POSTGRES_PASSWORD="$password" \
  -e POSTGRES_DB=ai-tracker \
  "$postgres_image" >/dev/null

stage='запуск тестового PostgreSQL'
for _ in $(seq 1 30); do
  if docker exec "$name" pg_isready -h 127.0.0.1 -U ai_tracker -d ai-tracker >/dev/null; then
    break
  fi
  sleep 2
done
docker exec "$name" pg_isready -h 127.0.0.1 -U ai_tracker -d ai-tracker >/dev/null

stage='создание и восстановление снимка'
docker compose exec -T postgres pg_dump -U ai_tracker -d ai-tracker -Fc \
  2>"$diagnostics/dump.log" \
  | docker exec -i "$name" pg_restore -U ai_tracker -d ai-tracker \
    --no-owner --no-privileges --exit-on-error \
    2>"$diagnostics/restore.log"

query() {
  docker exec "$name" psql -X -v ON_ERROR_STOP=1 -At -U ai_tracker -d ai-tracker -c "$1"
}
candidate() {
  docker run --rm --network "$name" -e AI_TRACKER_DATABASE_URL="$target_url" "$name-backend" "$@"
}

revision="$(query 'SELECT version_num FROM public.alembic_version')"
ledger_before="$(query 'SELECT count(*), coalesce(sum(cost_usd), 0) FROM public.api_usage')"
projects_before="$(query 'SELECT count(*) FROM public.projects')"
echo "Снимок базы: $revision, проектов: $projects_before, записей расходов: ${ledger_before%%|*}"
if [ "$(query "SELECT to_regclass('public.project_measurements') IS NOT NULL")" = t ]; then
  stage='подготовка и сверка истории замеров'
  candidate alembic upgrade 0018_prompt_schedule >"$diagnostics/upgrade-0018.log" 2>&1
  candidate python -m app.service.prompt_history_sync --check >"$diagnostics/history-check.log" 2>&1
fi

stage='миграция снимка'
head="$(candidate alembic heads | awk '/\(head\)$/ {print $1}')"
test -n "$head"
candidate alembic upgrade head >"$diagnostics/upgrade-head.log" 2>&1
stage='итоговая проверка'
test "$(query 'SELECT version_num FROM public.alembic_version')" = "$head"
test "$(query 'SELECT count(*), coalesce(sum(cost_usd), 0) FROM public.api_usage')" = "$ledger_before"
test "$(query 'SELECT count(*) FROM public.projects')" = "$projects_before"
test "$(query "SELECT confdeltype FROM pg_constraint
  WHERE conname='api_usage_project_fk' AND conrelid='public.api_usage'::regclass
  AND confrelid='public.projects'::regclass")" = c
echo "Пробное обновление прошло: миграция $head, число проектов, число и сумма расходов сохранены."
