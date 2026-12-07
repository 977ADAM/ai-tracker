# Final prompt-centric cutover (0019)

This revision is intentionally irreversible. Restore a pre-0019 PostgreSQL backup to roll back; do not reconstruct empty measurement tables. Stop every backend/worker/scheduler instance before migration. Finish or cancel all active old measurements, then back up and test the backup on a separate database. Use the actual database URL from your deployment, not an example URL.

1. On a restored copy at 0018, run `uv run python -m app.service.prompt_history_sync --check`.
2. Run `uv run alembic upgrade 0019_drop_measurement_storage` on the copy, then `uv run alembic current`. Expect `0019_drop_measurement_storage`.
3. Run the new migration integration tests (`uv run pytest tests/test_prompt_retirement_db.py -v`) with a separate test database. Run the full suite and the frontend check/build. Verify historical answers, costs, schedules and new prompt executions on the copy. No real provider credentials are needed for the migration.
4. Only after these checks, repeat the backup and upgrade against the stopped production database. Start the new version of backend and frontend together. The old history sync command is intentionally unavailable after 0019.

0019 reuses the 0015 importer and exact row reconciliation. It archives the old cached summaries in `execution_batches.snapshot._legacy.summary`, converts schedule references to batch IDs, preserves the ledger and its view, and drops four source tables without CASCADE. Any mismatch or dependency aborts the transaction. An unknown historical charge remains unknown/unlinked; it is not deleted or assigned an invented cost.

Historical measurement identifiers in `api_usage`, `execution_batches`, and the deprecated read-only response fields are retained for provenance/API compatibility. `last_measurement_cost_usd` now reports the latest completed grouped execution, including historical imported batches; it is not a spending cap. Old measurement writes are rejected. The historic repositories and regressions are test-only, using a separate schema at 0018 where applicable. Normal application startup requires revision 0019 and never reads the retired storage.
