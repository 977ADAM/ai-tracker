from uuid import uuid4

import pytest

from app.core.errors import ValidationError
from app.domain.projects import comparison_key, normalize_project
from app.domain.prompt_identity import match_prompts, prompt_id


def row(text, **values):
    return {"id": str(uuid4()), "text": text, "category": None, "group": None, "revision": 1, **values}


def test_match_explicit_and_legacy_reorder():
    a, b = row("A"), row("B")
    assert match_prompts([{"text": "B"}, {"text": "edited", "id": a["id"]}], [a, b]) == [b, a]
    assert match_prompts([{"text": "new"}], [a, b]) == [None]
    assert match_prompts([{"text": "A"}, {"text": "edited", "id": a["id"]}], [a, b]) == [None, a]


def test_unknown_or_duplicate_id_is_rejected():
    a = row("A")
    with pytest.raises(ValidationError):
        match_prompts([row("B")], [a])
    with pytest.raises(ValidationError):
        match_prompts([a, {**a, "text": "B"}], [a])
    with pytest.raises(ValidationError):
        prompt_id("not-a-uuid")


def test_identity_does_not_change_existing_comparison_key():
    settings = normalize_project({"brand": "Brand", "site_url": "https://example.com", "queries": [{"text": "A"}]})
    base = {"project": settings, "connections": [], "yandex": None, "metric_version": "test"}
    identified = {**base, "project": {**settings, "queries": [row("A")]}}
    assert comparison_key(base) == comparison_key(identified)
    normalized = normalize_project(identified["project"])
    assert normalized["queries"][0]["id"] == identified["project"]["queries"][0]["id"]
