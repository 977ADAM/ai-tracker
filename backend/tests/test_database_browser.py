from fastapi.testclient import TestClient

from app.core import database
from app.db import database_browser
from app.main import app


def test_database_routes_require_a_local_client():
    client = TestClient(app, base_url="http://127.0.0.1", client=("192.0.2.1", 50000))
    assert client.get("/api/v1/database/tables").status_code == 403
    assert client.get("/api/v1/database/tables/public/projects").status_code == 403
    assert client.get("/api/v1/database/browser").status_code == 403


def test_backend_renders_the_selected_table_and_escapes_values(monkeypatch):
    monkeypatch.setattr(
        database_browser,
        "list_tables",
        lambda _: [
            {"schema": "public", "name": "projects"},
            {"schema": "public", "name": "sample & rows"},
        ],
    )

    def preview(_, schema, table):
        assert (schema, table) == ("public", "sample & rows")
        return {
            "columns": ["payload"],
            "rows": [{"payload": "<script>alert(1)</script>"}],
        }

    monkeypatch.setattr(database_browser, "preview_table", preview)
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
    response = client.get(
        "/api/v1/database/browser",
        params={"schema": "public", "table": "sample & rows"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert 'aria-current="page">public.sample &amp; rows</a>' in response.text
    assert "public.projects</a>" in response.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in response.text
    assert "<script>" not in response.text


def test_catalog_and_first_ten_rows_in_primary_key_order(make_client, database_dsn):
    with database.connect(database_dsn) as db:
        schema = db.execute("SELECT current_schema()").fetchone()[0]
        db.execute(
            'CREATE TABLE "Sample Rows" (position integer, group_id integer, payload jsonb, '
            "PRIMARY KEY (group_id, position))"
        )
        db.execute(
            'INSERT INTO "Sample Rows" SELECT i, i % 2, NULL FROM generate_series(12, 1, -1) i'
        )
        db.commit()

    client = make_client(client_options={"client": ("127.0.0.1", 50000)})
    catalog = client.get("/api/v1/database/tables")
    assert catalog.status_code == 200
    assert {"schema": schema, "name": "Sample Rows"} in catalog.json()["tables"]
    assert all(
        not table["schema"].startswith("pg_") for table in catalog.json()["tables"]
    )

    response = client.get(f"/api/v1/database/tables/{schema}/Sample%20Rows")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "columns": ["position", "group_id", "payload"],
        "rows": [
            {"position": position, "group_id": position % 2, "payload": None}
            for position in [2, 4, 6, 8, 10, 12, 1, 3, 5, 7]
        ],
    }

    empty = client.get(f"/api/v1/database/tables/{schema}/projects").json()
    assert "id" in empty["columns"]
    assert empty["rows"] == []
    assert client.get(f"/api/v1/database/tables/{schema}/unknown").status_code == 404
