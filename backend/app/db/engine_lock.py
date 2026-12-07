"""Exclusive dispatcher ownership, independent of historical storage."""
from app.core import database
from app.core.errors import RunConflict
from app.db.project_storage import ProjectStorage


class EngineLockRepository(ProjectStorage):
    def acquire_engine_lock(self):
        db = database.connect(self.dsn, autocommit=True)
        try:
            row = db.execute(
                "SELECT pg_try_advisory_lock(730281, hashtext(current_schema()::text)) AS acquired"
            ).fetchone()
            if row is None or not row["acquired"]:
                raise RunConflict("Другой процесс движка уже запущен")
        except BaseException:
            db.close()
            raise
        return db
