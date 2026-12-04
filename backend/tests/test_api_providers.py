"""The connection settings endpoints."""

from __future__ import annotations

import json

from tests.fakes import ENDPOINT

CUSTOM_BODY = {"name": "Тест", "kind": "openai", "endpoint": ENDPOINT, "model": "m", "api_key": "secret-value"}


def test_creating_a_connection_never_returns_the_key(client):
    created = client.post("/api/providers", json=CUSTOM_BODY)
    assert created.status_code == 200
    assert "secret-value" not in created.text
    assert created.json()["configured"] is True
    assert "secret-value" not in client.get("/api/providers").text


def test_creating_a_connection_keeps_a_versioned_file(client, config_dir):
    """The settings dialog writes the versioned layout; creation must fit it."""
    (config_dir / "providers.json").write_text(
        json.dumps({"version": 2, "groups": [], "presets": {}}), encoding="utf-8"
    )

    created = client.post("/api/providers", json=CUSTOM_BODY)

    assert created.status_code == 200
    stored = json.loads((config_dir / "providers.json").read_text(encoding="utf-8"))
    assert stored["version"] == 2
    assert len(stored["groups"]) == 1
    assert stored["groups"][0]["models"][0]["model"] == "m"
    assert "secret-value" not in (config_dir / "providers.json").read_text(encoding="utf-8")


def test_listing_starts_with_the_unconfigured_presets(client):
    providers = client.get("/api/providers").json()
    assert [item["id"] for item in providers] == ["openai", "deepseek"]
    assert providers[0]["editable_fields"] == ["api_key"]
    assert providers[0]["can_reset"] is True
    assert providers[1]["editable_fields"] == ["api_key"]
    assert providers[1]["can_reset"] is True


def test_updating_a_connection_keeps_the_saved_key(client):
    created = client.post("/api/providers", json=CUSTOM_BODY).json()
    updated = client.put(f"/api/providers/{created['id']}", json={"name": "Новое имя"})
    assert updated.status_code == 200
    assert updated.json()["name"] == "Новое имя"
    assert updated.json()["configured"] is True


def test_rejects_an_unsafe_endpoint(client):
    response = client.post(
        "/api/providers",
        json={**CUSTOM_BODY, "endpoint": "http://localhost/chat/completions"},
    )
    assert response.status_code == 400
    assert isinstance(response.json()["detail"], str)


def test_rejects_editing_an_unknown_connection(client):
    response = client.put("/api/providers/nope", json={"name": "Тест", "endpoint": ENDPOINT, "model": "m"})
    assert response.status_code == 400


def test_deletes_a_connection(client):
    created = client.post("/api/providers", json=CUSTOM_BODY).json()
    response = client.delete(f"/api/providers/{created['id']}")
    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert [item["id"] for item in client.get("/api/providers").json()] == ["openai", "deepseek"]


def test_configuring_a_preset_keeps_its_metadata(client):
    response = client.put("/api/providers/openai", json={"api_key": "abc"})
    assert response.status_code == 200
    body = response.json()
    assert body["model"] == "gpt-4o-mini"
    assert body["endpoint"] == ENDPOINT
    assert "scope" not in body
    assert "abc" not in response.text


def test_resetting_a_preset_keeps_it_listed(client):
    client.put("/api/providers/openai", json={"api_key": "abc"})
    assert client.delete("/api/providers/openai").status_code == 200
    providers = client.get("/api/providers").json()
    assert [item["id"] for item in providers] == ["openai", "deepseek"]
    assert all(item["configured"] is False for item in providers)


def test_an_unreadable_configuration_is_reported_as_unavailable(client, config_dir):
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "providers.json").write_text("{", encoding="utf-8")
    assert client.get("/api/providers").status_code == 503


SETTINGS_BODY = {
    "name": "Demo", "endpoint": ENDPOINT, "api_key": "shared-secret",
    "models": [{"model": "api-a", "name": "A"}, {"model": "api-b", "name": "B"}],
}


def test_settings_create_provider_from_base_url(client):
    response = client.post("/api/settings/providers", json={
        **SETTINGS_BODY,
        "endpoint": "https://api.deepseek.com/v1",
    })

    assert response.status_code == 200
    group = response.json()
    assert group["endpoint"] == "https://api.deepseek.com/v1/chat/completions"
    model_id = group["models"][0]["id"]
    model = next(item for item in client.get("/api/providers").json() if item["id"] == model_id)
    assert model["endpoint"] == "https://api.deepseek.com/v1/chat/completions"


def test_settings_routes_create_update_list_and_delete_a_group(client):
    created = client.post("/api/settings/providers", json=SETTINGS_BODY)
    assert created.status_code == 200
    group = created.json()
    assert len(group["models"]) == 2
    assert group["configured"] is True
    assert "shared-secret" not in created.text

    listed = client.get("/api/settings/providers")
    assert listed.status_code == 200
    assert listed.json() == [group]
    assert "shared-secret" not in listed.text

    updated = client.put(f"/api/settings/providers/{group['id']}", json={
        "name": "Demo renamed", "endpoint": ENDPOINT, "api_key": "",
        "models": [{**group["models"][0], "name": "A renamed"}, group["models"][1]],
    })
    assert updated.status_code == 200
    assert updated.json()["models"][0]["name"] == "A renamed"
    assert updated.json()["configured"] is True
    assert client.delete(f"/api/settings/providers/{group['id']}").json() == {"deleted": True}
    assert client.get("/api/settings/providers").json() == []


def test_settings_rejects_empty_and_duplicate_model_lists(client):
    assert client.post("/api/settings/providers", json={**SETTINGS_BODY, "models": []}).status_code == 400
    duplicate = [{"id": "same", "model": "api-a", "name": "A"}, {"id": "same", "model": "api-b", "name": "B"}]
    assert client.post("/api/settings/providers", json={**SETTINGS_BODY, "models": duplicate}).status_code == 400


def test_settings_rejects_model_id_from_another_group(client):
    first = client.post("/api/settings/providers", json=SETTINGS_BODY).json()
    response = client.post("/api/settings/providers", json={
        **SETTINGS_BODY, "name": "Another", "models": [{**first["models"][0]}],
    })
    assert response.status_code == 400


def test_settings_rejects_invalid_endpoint_and_long_name(client):
    assert client.post("/api/settings/providers", json={**SETTINGS_BODY, "endpoint": "http://localhost/chat/completions"}).status_code == 400
    assert client.post("/api/settings/providers", json={**SETTINGS_BODY, "name": "x" * 101}).status_code == 400


def test_settings_delete_drops_shared_key(client, secrets):
    group_id = client.post("/api/settings/providers", json=SETTINGS_BODY).json()["id"]
    assert secrets.get_password("ai-tracker", group_id) == "shared-secret"
    assert client.delete(f"/api/settings/providers/{group_id}").status_code == 200
    assert secrets.get_password("ai-tracker", group_id) is None
