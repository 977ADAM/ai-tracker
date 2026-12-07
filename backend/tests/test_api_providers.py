"""Public compatibility after removing custom provider writes."""

from app.db.provider_catalog import CatalogEntry, CatalogRepository


def test_only_configured_catalog_connections_are_exposed(client, settings, secrets, repository):
    from app.domain.models import Connection

    repository.save(Connection("old", "Old", "openai", "legacy", "https://legacy.example/v1/chat/completions"), "old-key")
    catalog = CatalogRepository(settings.config_dir, secrets, service_name=settings.service_name)
    catalog.save(CatalogEntry("mistral", "mistral-small-latest", "Mistral Small"), "new-key")

    response = client.get("/api/v1/settings/providers")
    assert response.status_code == 200
    assert [(item["connection_id"], item["model"]) for item in response.json() if item["configured"]] == [
        ("catalog:mistral", "mistral-small-latest")
    ]
    assert "new-key" not in response.text and "old-key" not in response.text
    for method in (client.put, client.delete):
        assert method("/api/v1/providers/catalog:mistral").status_code == 404
    assert client.post("/api/v1/settings/providers", json={}).status_code == 405
