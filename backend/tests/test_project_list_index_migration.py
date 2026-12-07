"""Verify the index used for ordered project pages."""

from app.core import database
from tests.conftest import BASE_DSN
from tests.foundation_benchmark import migrate, temporary_schema

INDEX_NAME = "projects_created_at_id_idx"


def test_project_list_ordering_index_upgrade_and_downgrade():
    with temporary_schema(BASE_DSN) as dsn:
        migrate(dsn, "upgrade", "0011_project_prompts")
        migrate(dsn, "upgrade", "0012_project_list_ordering")
        with database.connect(dsn) as db:
            row = db.execute(
                """SELECT indexrelid::regclass::text, pg_get_indexdef(indexrelid)
                   FROM pg_index
                   WHERE indrelid = 'projects'::regclass AND indisvalid""",
            ).fetchall()
            indexes = {item[0]: item[1] for item in row}
            assert INDEX_NAME in indexes
            assert "USING btree (created_at DESC, id DESC)" in indexes[INDEX_NAME]

        migrate(dsn, "downgrade", "0011_project_prompts")
        with database.connect(dsn) as db:
            assert db.execute("SELECT to_regclass(?)", (INDEX_NAME,)).fetchone()[0] is None
