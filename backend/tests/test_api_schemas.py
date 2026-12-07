"""The transport contract: schemas must neither leak nor drop a field.

`response_model` filters the payload through the schema, so a field added to a
service view but missing from its schema would silently disappear from the API
and break the browser BFF. These tests pin both directions.
"""

from __future__ import annotations

from app.api.schemas.provider_settings import CatalogProviderResponse
from app.db.provider_catalog import CatalogEntry, CatalogRepository
from tests.fakes import ProviderFactorySpy

# Fields the browser reads through the BFF projection in frontend/src/lib/server/python-api.ts.
BROWSER_PROVIDER_FIELDS = {
    "id", "name", "configured", "connection_id", "model", "model_name",
    "folder_id", "web_search", "search_mode", "search_reason", "requires_folder_id",
}
INVALID_PROJECT_BODY = {
    "brand": "Ромашка",
    "site_url": "https://example.com",
    "queries": "не список",
}


def test_a_provider_payload_carries_every_declared_key(client, settings, secrets):
    catalog = CatalogRepository(settings.config_dir, secrets, service_name=settings.service_name)
    catalog.save(CatalogEntry("mistral", "mistral-small-latest", "Mistral Small"), "key")
    providers = client.get("/api/v1/settings/providers").json()

    [provider] = [item for item in providers if item["configured"]]
    assert BROWSER_PROVIDER_FIELDS <= set(provider)
    assert set(provider) == set(CatalogProviderResponse.model_fields)
    assert provider["connection_id"] == "catalog:mistral"


def test_a_wrong_typed_body_is_rejected_as_400_not_422(client):
    response = client.post("/api/v1/projects", json=INVALID_PROJECT_BODY)

    assert response.status_code == 400
    assert response.json() == {"detail": "Некорректное поле «queries»"}


def test_a_missing_required_field_is_rejected_as_400(client):
    response = client.post("/api/v1/projects", json={"site_url": "https://example.com"})

    assert response.status_code == 400
    assert response.json() == {"detail": "Некорректное поле «brand»"}


def test_a_missing_body_is_rejected_as_400(client):
    response = client.post("/api/v1/projects")

    assert response.status_code == 400
    assert response.json() == {"detail": "Некорректный запрос"}


def test_a_rejected_schema_never_reaches_the_service(make_client):
    spy = ProviderFactorySpy()
    client = make_client(provider_factory=spy)

    client.post("/api/v1/projects", json=INVALID_PROJECT_BODY)

    assert spy.keys == []


def test_openapi_documents_the_project_list_response():
    from app.main import app

    spec = app.openapi()
    response = spec["paths"]["/api/v1/projects"]["get"]["responses"]["200"]
    schema = response["content"]["application/json"]["schema"]
    models = spec["components"]["schemas"]
    assert schema["$ref"] == "#/components/schemas/ProjectListResponse"
    page = models["ProjectListResponse"]
    assert set(page["required"]) == {"items", "cursor"}
    project = models[page["properties"]["items"]["items"]["$ref"].rsplit("/", 1)[-1]]
    fields = project["properties"]
    assert set(fields) == {"id", "name", "brand", "site_url", "connections", "active_measurement"}
    assert {"$ref": "#/components/schemas/MeasurementProgress"} in fields["active_measurement"]["anyOf"]
    assert {"type": "null"} in fields["active_measurement"]["anyOf"]
    measurement = models["MeasurementReportResponse"]["properties"]
    assert {"snapshot", "aggregates", "comparison"} <= measurement.keys()
    assert "search_engines" in models["MeasurementSnapshotResponse"]["properties"]


def test_openapi_documents_search_engines_for_project_writes():
    from app.main import app

    spec = app.openapi()
    for path, method in (("/api/v1/projects", "post"), ("/api/v1/projects/{id}", "put")):
        body = spec["paths"][path][method]["requestBody"]["content"]["application/json"]
        model = body["schema"]["$ref"].rsplit("/", 1)[-1]
        fields = spec["components"]["schemas"][model]["properties"]
        assert fields["search_engines"]["type"] == "array"
        assert not {"yandex_enabled", "yandex_region", "yandex_depth"} & fields.keys()
        assert fields["connections"]["type"] == "array"
        assert "connection_ids" not in fields


def test_openapi_documents_every_operation(client):
    spec = client.get("/openapi.json").json()

    assert set(spec["paths"]) == {
        "/api/v1/projects", "/api/v1/projects/{id}", "/api/v1/projects/{id}/measurements", "/api/v1/projects/{id}/generate", "/api/v1/projects/import-prompts",
        "/api/v1/measurements/{id}", "/api/v1/measurements/{id}/progress", "/api/v1/measurements/{id}/rows", "/api/v1/measurements/{id}/cancel",
        "/api/v1/config", "/api/v1/health", "/api/v1/version", "/api/v1/pricing", "/api/v1/usage/report",
        "/api/v1/projects/{id}/budget", "/api/v1/projects/{id}/schedule", "/api/v1/projects/{id}/schedule/preview", "/api/v1/projects/{id}/schedule/runs",
        "/api/v1/projects/{id}/analytics/series", "/api/v1/projects/{id}/analytics/overview",
        "/api/v1/projects/{id}/analytics/timeline", "/api/v1/projects/{id}/analytics/models",
        "/api/v1/projects/{id}/analytics/competitors", "/api/v1/projects/{id}/analytics/prompts",
        "/api/v1/projects/{id}/analytics/sources", "/api/v1/projects/{id}/analytics/search",
        "/api/v1/projects/{id}/analytics/export", "/api/v1/projects/{id}/analytics/dashboard",
        "/api/v1/projects/{id}/analytics/prompt-dashboard",
        "/api/v1/projects/{id}/analytics/prompt-details", "/api/v1/projects/{id}/analytics/prompt-export",
        "/api/v1/projects/{project_id}/prompts/{prompt_id}/executions",
        "/api/v1/executions/{execution_id}", "/api/v1/executions/{execution_id}/cancel", "/api/v1/executions/{execution_id}/rerun",
        "/api/v1/executions/{execution_id}/attempts/{kind}/{attempt_id}/retry",
        "/api/v1/projects/{project_id}/batches", "/api/v1/batches/{batch_id}", "/api/v1/batches/{batch_id}/cancel",
        "/api/v1/settings/providers", "/api/v1/settings/providers/{provider_id}",
        "/api/v1/settings/providers/{provider_id}/models", "/api/v1/settings/providers/{provider_id}/test",
        "/api/v1/settings/search", "/api/v1/settings/search/credentials",
        "/api/v1/settings/seo", "/api/v1/settings/seo/credentials", "/api/v1/settings/seo/test",
    }
    for path, operations in spec["paths"].items():
        for method, operation in operations.items():
            # One documented success status per operation: 200 for a result,
            # 202 for a job that keeps running in the background.
            success = [status for status in ("200", "201", "202", "204") if status in operation["responses"]]
            assert len(success) == 1, (method, path)
            if path.endswith(("/analytics/export", "/analytics/prompt-export")):
                content = operation["responses"]["200"]["content"]
                assert set(content) == {"text/csv", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
                assert all(item["schema"] == {"type": "string", "format": "binary"} for item in content.values())
            elif success[0] != "204":
                assert operation["responses"][success[0]]["content"]["application/json"]["schema"], (method, path)
            # Schema violations answer 400, so an advertised 422 would be a lie.
            assert "422" not in operation["responses"], (method, path)

    for name in ("CatalogSelection", "CatalogProviderResponse", "ErrorResponse",
                 "SearchSettingsWriteRequest", "SearchSettingsResponse", "YandexSettingsResponse",
                 "SeoSettingsWriteRequest", "SeoSettingsResponse", "SeoSettingsTestResponse"):
        assert name in spec["components"]["schemas"]
