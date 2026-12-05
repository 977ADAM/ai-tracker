"""The transport contract: schemas must neither leak nor drop a field.

`response_model` filters the payload through the schema, so a field added to a
service view but missing from its schema would silently disappear from the API
and break the browser BFF. These tests pin both directions.
"""

from __future__ import annotations

from app.api.schemas import ProviderResponse
from app.db.provider_catalog import CatalogEntry, CatalogRepository
from tests.fakes import ProviderFactorySpy

# Fields the browser reads through the BFF projection in frontend/src/lib/server/python-api.ts.
BROWSER_PROVIDER_FIELDS = {
    "id", "name", "kind", "endpoint", "model", "configured",
    "editable_fields", "can_reset", "can_delete",
    "status_label", "delete_label", "delete_prompt", "delete_success",
}
INVALID_PROJECT_BODY = {
    "brand": "Ромашка",
    "site_url": "https://example.com",
    "queries": "не список",
}


def test_a_provider_payload_carries_every_declared_key(client, settings, secrets):
    catalog = CatalogRepository(settings.config_dir, secrets, service_name=settings.service_name)
    catalog.save(CatalogEntry("mistral", "mistral-small-latest", "Mistral Small"), "key")
    providers = client.get("/api/providers").json()

    assert len(providers) == 1
    assert BROWSER_PROVIDER_FIELDS <= set(providers[0])
    assert set(providers[0]) == set(ProviderResponse.model_fields)
    assert providers[0]["id"] == "catalog:mistral"


def test_a_wrong_typed_body_is_rejected_as_400_not_422(client):
    response = client.post("/api/projects", json=INVALID_PROJECT_BODY)

    assert response.status_code == 400
    assert response.json() == {"detail": "Некорректное поле «queries»"}


def test_a_missing_required_field_is_rejected_as_400(client):
    response = client.post("/api/projects", json={"site_url": "https://example.com"})

    assert response.status_code == 400
    assert response.json() == {"detail": "Некорректное поле «brand»"}


def test_a_missing_body_is_rejected_as_400(client):
    response = client.post("/api/projects")

    assert response.status_code == 400
    assert response.json() == {"detail": "Некорректный запрос"}


def test_a_rejected_schema_never_reaches_the_service(make_client):
    spy = ProviderFactorySpy()
    client = make_client(provider_factory=spy)

    client.post("/api/projects", json=INVALID_PROJECT_BODY)

    assert spy.keys == []


def test_openapi_documents_every_operation(client):
    spec = client.get("/openapi.json").json()

    assert set(spec["paths"]) == {
        "/api/projects", "/api/projects/{id}", "/api/projects/{id}/measurements", "/api/projects/{id}/generate", "/api/projects/import-prompts",
        "/api/measurements/{id}", "/api/measurements/{id}/progress", "/api/measurements/{id}/rows", "/api/measurements/{id}/cancel",
        "/api/config", "/api/version", "/api/pricing", "/api/usage/report",
        "/api/projects/{id}/budget", "/api/projects/{id}/schedule", "/api/projects/{id}/schedule/preview", "/api/projects/{id}/schedule/runs",
        "/api/projects/{id}/analytics/series", "/api/projects/{id}/analytics/overview",
        "/api/projects/{id}/analytics/timeline", "/api/projects/{id}/analytics/models",
        "/api/projects/{id}/analytics/competitors", "/api/projects/{id}/analytics/prompts",
        "/api/projects/{id}/analytics/sources", "/api/projects/{id}/analytics/search",
        "/api/projects/{id}/analytics/export", "/api/projects/{id}/analytics/dashboard",
        "/api/providers",
        "/api/settings/providers", "/api/settings/providers/{provider_id}",
        "/api/settings/providers/{provider_id}/models", "/api/settings/providers/{provider_id}/test",
        "/api/settings/search", "/api/settings/search/credentials",
        "/api/settings/seo", "/api/settings/seo/credentials", "/api/settings/seo/test",
    }
    for path, operations in spec["paths"].items():
        for method, operation in operations.items():
            # One documented success status per operation: 200 for a result,
            # 202 for a job that keeps running in the background.
            success = [status for status in ("200", "201", "202", "204") if status in operation["responses"]]
            assert len(success) == 1, (method, path)
            if path.endswith("/analytics/export"):
                content = operation["responses"]["200"]["content"]
                assert set(content) == {"text/csv", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
                assert all(item["schema"] == {"type": "string", "format": "binary"} for item in content.values())
            elif success[0] != "204":
                assert operation["responses"][success[0]]["content"]["application/json"]["schema"], (method, path)
            # Schema violations answer 400, so an advertised 422 would be a lie.
            assert "422" not in operation["responses"], (method, path)

    for name in ("CatalogSelection", "CatalogProviderResponse", "ProviderResponse", "ErrorResponse",
                 "SearchSettingsWriteRequest", "SearchSettingsResponse", "YandexSettingsResponse",
                 "SeoSettingsWriteRequest", "SeoSettingsResponse", "SeoSettingsTestResponse"):
        assert name in spec["components"]["schemas"]
