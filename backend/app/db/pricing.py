"""Append-only tariff versions. No in-place edit of historical prices."""

from uuid import uuid4

from app.core.errors import PricingRevisionConflict
from app.db.project_storage import ProjectStorage
from app.domain.pricing import RATE_FIELDS


def current_tariff(db, provider, model):
    return db.execute("""SELECT * FROM model_pricing WHERE provider=? AND model=?
        ORDER BY revision DESC LIMIT 1""", (provider, model or "")).fetchone()


class PricingRepository(ProjectStorage):
    def list(self):
        with self.connection() as db:
            return db.execute("""SELECT DISTINCT ON (provider, model) * FROM model_pricing
                ORDER BY provider, model, revision DESC""").fetchall()

    def save(self, provider, model, expected_revision, rates):
        with self.connection(True) as db:
            # Infrequent settings writes are serialized, including the first insert.
            # Readers (including usage reservations) do not take this lock.
            db.execute("LOCK TABLE model_pricing IN SHARE ROW EXCLUSIVE MODE")
            current = current_tariff(db, provider, model)
            revision = current["revision"] if current else 0
            if expected_revision != revision:
                raise PricingRevisionConflict("Тариф изменён другим сотрудником. Обновите список")
            if current and all(current[field] == rates[field] for field in RATE_FIELDS):
                return current
            return db.execute("""INSERT INTO model_pricing
                (id, provider, model, revision, input_per_million, output_per_million,
                 cached_per_million, creation_per_million, search_per_thousand)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING *""",
                (str(uuid4()), provider, model, revision + 1, *(rates[f] for f in RATE_FIELDS))).fetchone()
