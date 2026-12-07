"""Read-only previews of tables in the configured PostgreSQL database."""

from psycopg import sql

from app.core import database

TABLES = """
    SELECT c.oid, n.nspname AS schema, c.relname AS name
    FROM pg_catalog.pg_class c
    JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
    WHERE c.relkind IN ('r', 'p')
      AND left(n.nspname, 3) <> 'pg_' AND n.nspname <> 'information_schema'
      AND has_schema_privilege(n.oid, 'USAGE') AND has_table_privilege(c.oid, 'SELECT')
"""


def _read_only(db: database.Connection) -> None:
    db.execute("SET TRANSACTION READ ONLY")
    db.execute("SET LOCAL statement_timeout = '5s'")


def list_tables(dsn: str) -> list[dict[str, str]]:
    with database.connect(dsn) as db:
        _read_only(db)
        return [
            {"schema": row["schema"], "name": row["name"]}
            for row in db.execute(TABLES + " ORDER BY n.nspname, c.relname")
        ]


def preview_table(dsn: str, schema: str, name: str):
    with database.connect(dsn) as db:
        _read_only(db)
        table = db.execute(
            TABLES + " AND n.nspname = ? AND c.relname = ?", (schema, name)
        ).fetchone()
        if table is None:
            return None

        columns = db.execute(
            """SELECT a.attname AS name, array_position(i.indkey::smallint[], a.attnum) AS key_position
               FROM pg_catalog.pg_attribute a
               LEFT JOIN pg_catalog.pg_index i ON i.indrelid = a.attrelid AND i.indisprimary
               WHERE a.attrelid = ? AND a.attnum > 0 AND NOT a.attisdropped
               ORDER BY a.attnum""",
            (table["oid"],),
        ).fetchall()
        key_columns = sorted(
            (column for column in columns if column["key_position"] is not None),
            key=lambda column: column["key_position"],
        )
        order = sql.SQL("")
        if key_columns:
            order = sql.SQL(" ORDER BY {}").format(
                sql.SQL(", ").join(
                    sql.Identifier(column["name"]) for column in key_columns
                )
            )

        preview = sql.SQL(
            "SELECT to_jsonb(sample) AS row FROM (SELECT * FROM {}{} LIMIT 10) sample"
        ).format(sql.Identifier(table["schema"], table["name"]), order)
        rows = db.raw.execute(preview).fetchall()
        return {
            "columns": [column["name"] for column in columns],
            "rows": [row["row"] for row in rows],
        }
