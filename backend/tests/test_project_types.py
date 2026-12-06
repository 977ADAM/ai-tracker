"""Regression checks for the typed report and dashboard contracts (no database)."""

from types import SimpleNamespace

from app.domain.measurement_report import build_measurement_report, compare_measurements
from app.domain.project_types import Aggregates, Comparison, Progress, ProjectSummary
from app.domain.projects import normalize_project
from app.service.projects import ProjectService


def project_settings():
    return normalize_project({
        "brand": "Brand",
        "site_url": "https://example.com",
        "competitors": [{"brand": "Rival", "site_url": "https://rival.example"}],
        "queries": [{"text": "Which brand?", "group": "Products"}],
        "connection_ids": ["m1"],
        "yandex_enabled": True,
    })


def snapshot():
    return {
        "project": project_settings(),
        "connections": [{
            "connection_id": "m1", "name": "Model", "kind": "openai",
            "endpoint": "https://api.example.com", "model": "model",
            "answer_mode": "text", "thinking_disabled": False,
        }],
        "classifier": {"endpoint": "https://api.example.com", "model": "judge", "prompt_version": "v1"},
        "yandex": {"region": 213, "mode": "async"},
        "metric_version": "project-metrics-v2",
    }


def test_aggregates_keep_wire_shape_and_values():
    rows = [{
        "query_index": 0, "connection_id": "m1", "status": "success",
        "answer": "Brand and Rival", "brand_mentioned": True,
        "domain_mentioned": False, "sentiment_status": "completed",
        "sentiment": {"label": "positive", "evidence": "Brand"},
    }]
    search = [{"status": "success", "documents": [{"url": "https://example.com/", "title": "Home"}]}]
    report = build_measurement_report(snapshot(), rows, search)
    assert report.keys() == Aggregates.__required_keys__ | Aggregates.__optional_keys__
    assert report["progress"].keys() == Progress.__required_keys__
    assert report["progress"] == {
        "model_done": 1, "model_total": 1, "sentiment_done": 1,
        "sentiment_total": 1, "search_done": 1, "search_total": 1,
    }
    assert report["visibility"] == 1.0
    assert report["sentiment"] == {"positive": 1, "neutral": 0, "negative": 0, "unknown": 0}
    assert report["competitors"] == [{
        "brand": "Rival", "site_url": "https://rival.example", "successful": 1,
        "mentioned": 1, "visibility": 1.0,
    }]
    assert report["search"][0]["average_position"] == 1
    assert report["groups"][0]["name"] == "Products"
    current = {"snapshot": snapshot(), "status": "completed", "aggregates": report}
    comparison = compare_measurements(current, current)
    assert comparison.keys() == Comparison.__required_keys__
    assert comparison == {
        "visibility_delta": 0.0, "mentioned_delta": 0,
        "sentiment_delta": {"positive": 0, "neutral": 0, "negative": 0}, "reason": None,
    }


def test_dashboard_projection_preserves_repository_record():
    project = {**project_settings(), "id": "p1", "revision": 1, "created_at": "t", "updated_at": "t"}
    repository = SimpleNamespace(list_page=lambda cursor, limit: {"items": [project], "cursor": "next"})
    measurements = SimpleNamespace(active_project_progress=lambda ids: {})
    connections = SimpleNamespace(all=list)
    result = ProjectService(repository, measurements, connections).list_page()
    assert result["cursor"] == "next"
    assert result["items"][0] == {
        **{key: project[key] for key in ("id", "name", "brand", "site_url")},
        "active_measurement": None,
        "connections": [{"connection_id": "m1", "name": "Удалённая модель"}],
    }
    assert ProjectSummary.__required_keys__ <= result["items"][0].keys()
    assert "connections" not in project and "active_measurement" not in project
