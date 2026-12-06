"""Translate stored project and measurement settings to the HTTP contract."""

from collections.abc import Mapping

from app.domain.project_types import ConnectionLabel, MeasurementReport
from app.domain.search import TOP_RESULTS


def _project_settings(record: Mapping[str, object]) -> dict:
    project = dict(record)
    project.pop("connection_ids", None)
    enabled = project.pop("yandex_enabled", False)
    region = project.pop("yandex_region", 213)
    depth = project.pop("yandex_depth", TOP_RESULTS)
    project["search_engines"] = [{"provider": "yandex", "region": region, "depth": depth}] if enabled else []
    return project


def public_project(record: Mapping[str, object], connections: list[ConnectionLabel]) -> dict:
    return {**_project_settings(record), "connections": connections}


def public_measurement(report: MeasurementReport) -> dict:
    snapshot = dict(report["snapshot"])
    search = snapshot.pop("yandex", None)
    snapshot["project"] = _project_settings(report["snapshot"]["project"])
    snapshot["search_engines"] = (
        [{"provider": "yandex", "depth": TOP_RESULTS, **search}] if search is not None else []
    )
    return {**report, "snapshot": snapshot}
