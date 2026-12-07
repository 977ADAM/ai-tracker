"""Populate derived reports from history after Alembic upgrade."""

from app.core import database
from app.core.config import Settings, load_env_file
from tests.legacy.measurement_repository import MeasurementRepository


def main() -> None:
    load_env_file()
    repository = MeasurementRepository(Settings.from_env().database_url)
    total = 0
    try:
        while count := repository.backfill_summaries():
            total += count
            print(f"Агрегатов сохранено: {total}", flush=True)
        print(f"Готово. Агрегатов обновлено: {total}")
    finally:
        database.close_pools()


if __name__ == "__main__":
    main()
