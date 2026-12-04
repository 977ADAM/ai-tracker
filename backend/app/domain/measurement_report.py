"""Server-only aggregates from saved outcomes, never from model-written totals."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict
from typing import cast

from app.domain.answer_metrics import (
    ModelRowValue,
    brand_position_with_aliases,
    citation_metric,
    source_counts,
)
from app.domain.matching import mentions_phrase
from app.domain.project_types import (
    Aggregates,
    ComparableMeasurement,
    Comparison,
    CompetitorMetric,
    GroupMetric,
    MeasurementSnapshot,
    MetricValue,
    ModelMetric,
    ModelReportRow,
    Progress,
    QueryMetric,
    SearchMetric,
    SearchReportRow,
    SentimentCounts,
    Visibility,
)
from app.domain.projects import comparison_key, project_host_matches
from app.domain.search import SearchDocument, first_matching_result, result_url_host
from app.domain.seo_answer import answer_from_dict
from app.domain.site_fetch import canonical_host


def _metric(
    rows: Sequence[ModelReportRow], brand: str, host: str,
    aliases: Sequence[str] = (),
) -> Visibility:
    answered = [r for r in rows if r["status"] == "success"]
    n = len(answered)

    def matched(row: ModelReportRow) -> bool:
        return any(
            mentions_phrase(row.get("answer") or "", name) for name in (brand, *aliases)
        )

    mentions = 0
    sentiment: SentimentCounts = {"positive": 0, "neutral": 0, "negative": 0, "unknown": 0}
    for r in answered:
        if matched(r):
            mentions += 1
            sentiment[(r.get("sentiment") or {}).get("label", "unknown")] += 1
    return {
        "successful": n,
        "mentioned": mentions,
        "visibility": round(mentions / n, 4) if n else None,
        "sentiment": sentiment,
    }


def build_measurement_report(
    snapshot: MeasurementSnapshot,
    model_rows: Sequence[ModelReportRow],
    search_rows: Sequence[SearchReportRow],
) -> Aggregates:
    p = snapshot["project"]
    host = canonical_host(p["site_url"])
    planned = len(p["queries"]) * len(snapshot["connections"])
    visibility = _metric(model_rows, p["brand"], host, p.get("brand_aliases", []))
    successful = [r for r in model_rows if r["status"] == "success"]
    values = [
        ModelRowValue(
            r["connection_id"],
            r["query_index"],
            "found" if r.get("brand_mentioned") else "absent",
            r.get("answer"),
            r.get("brand_mentioned"),
            r.get("domain_mentioned"),
            seo_answer=answer_from_dict(r["evidence"]) if r.get("evidence") else None,
        )
        for r in successful
    ]
    # Index once instead of scanning all answers for every prompt and group.
    # Preserve row order, group order and the treatment of out-of-range indexes.
    group_by_index = {i: q.get("group") or "Без группы" for i, q in enumerate(p["queries"])}
    by_query: dict[int, list[ModelReportRow]] = defaultdict(list)
    by_connection: dict[str, list[ModelReportRow]] = defaultdict(list)
    by_group: dict[str, list[ModelReportRow]] = {name: [] for name in group_by_index.values()}
    for r in model_rows:
        by_query[r["query_index"]].append(r)
        by_connection[r["connection_id"]].append(r)
        group_name = group_by_index.get(r["query_index"])
        if group_name is not None:
            by_group[group_name].append(r)
    models: list[ModelMetric] = []
    for c in snapshot["connections"]:
        rows = by_connection[c["connection_id"]]
        metric = _metric(rows, p["brand"], host, p.get("brand_aliases", []))
        models.append(
            {
                **metric,
                "connection_id": c["connection_id"],
                "name": c["name"],
                "planned": len(p["queries"]),
                "position": {
                    k: cast(MetricValue, asdict(v))
                    for k, v in brand_position_with_aliases(
                        values,
                        c["connection_id"],
                        p["brand"],
                        host,
                        [
                            (
                                canonical_host(r["site_url"])
                                if r["site_url"]
                                else r["brand"]
                            )
                            for r in p["competitors"]
                        ],
                        p.get("brand_aliases", []),
                        p.get("include_subdomains", True),
                    ).items()
                },
                "citation": cast(
                    MetricValue,
                    asdict(citation_metric(
                        values,
                        c["connection_id"],
                        host,
                        p.get("include_subdomains", True),
                    )),
                ),
            }
        )
    queries: list[QueryMetric] = [
        {
            "text": q["text"],
            "category": q.get("category"),
            "group": q.get("group"),
            **_metric(
                by_query[i],
                p["brand"],
                host,
                p.get("brand_aliases", []),
            ),
        }
        for i, q in enumerate(p["queries"])
    ]
    group_metrics: list[GroupMetric] = [
        {
            "name": name,
            **_metric(
                rows,
                p["brand"],
                host,
                p.get("brand_aliases", []),
            ),
        }
        for name, rows in by_group.items()
    ]
    sources = source_counts(values, host, p.get("include_subdomains", True))
    competitors: list[CompetitorMetric] = []
    for c in p["competitors"]:
        metric = _metric(
            model_rows,
            c["brand"],
            canonical_host(c["site_url"]) if c["site_url"] else "",
        )
        # Competitor sentiment is not classified: only its visibility is available.
        competitors.append(
            {
                "brand": c["brand"],
                "site_url": c["site_url"],
                "successful": metric["successful"],
                "mentioned": metric["mentioned"],
                "visibility": metric["visibility"],
            }
        )
    model_errors = sum(
        r["status"] in ("error", "cancelled", "interrupted") for r in model_rows
    )
    search_errors = sum(
        r["status"] in ("error", "cancelled", "interrupted") for r in search_rows
    )
    terminal = ("success", "error", "cancelled", "interrupted")
    progress: Progress = {
        "model_done": sum(r["status"] in terminal for r in model_rows),
        "model_total": planned,
        "sentiment_done": sum(
            r.get("sentiment_status") in ("completed", "unknown") for r in model_rows
        ),
        "sentiment_total": visibility["mentioned"],
        "search_done": sum(r["status"] in terminal for r in search_rows),
        "search_total": len(search_rows),
    }
    search: list[SearchMetric] = []
    if p["yandex_enabled"]:
        depth = p.get("yandex_depth", 10)
        good = [r for r in search_rows if r["status"] == "success"]
        for site in [
            {"brand": p["brand"], "site_url": p["site_url"]},
            *p["competitors"],
        ]:
            if not site["site_url"]:
                continue
            positions = []
            for r in good:
                match = first_matching_result(
                    canonical_host(site["site_url"]),
                    tuple(SearchDocument(**d) for d in r["documents"]),
                    depth,
                )
                if site["site_url"] == p["site_url"] and not p.get(
                    "include_subdomains", True
                ):
                    match = next(
                        (
                            (index, doc["url"])
                            for index, doc in enumerate(r["documents"][:depth], 1)
                            if result_url_host(doc["url"])
                            and project_host_matches(p, doc["url"])
                        ),
                        None,
                    )
                if match:
                    positions.append(match[0])
            search.append(
                {
                    **site,
                    "successful": len(good),
                    "found": len(positions),
                    "visibility": len(positions) / len(good) if good else None,
                    "average_position": sum(positions) / len(positions)
                    if positions
                    else None,
                }
            )
    return {
        **visibility,
        "planned": planned,
        "models": models,
        "queries": queries,
        "groups": group_metrics,
        "sources": sources,
        "competitors": competitors,
        "model_errors": model_errors,
        "search_errors": search_errors,
        "progress": progress,
        "search": search,
    }


def compare_measurements(
    current: ComparableMeasurement, previous: ComparableMeasurement | None,
) -> Comparison:
    result: Comparison = {
        "visibility_delta": None,
        "mentioned_delta": None,
        "sentiment_delta": None,
        "reason": None,
    }
    if previous is None:
        result["reason"] = "Первый замер в этой серии настроек"
        return result
    if comparison_key(current["snapshot"]) != comparison_key(previous["snapshot"]):
        result["reason"] = "Настройки изменились: новая серия замеров"
        return result
    a, b = current["aggregates"], previous["aggregates"]
    if (
        current["status"] != "completed"
        or previous["status"] != "completed"
        or a["successful"] != a["planned"]
        or b["successful"] != b["planned"]
    ):
        result["reason"] = "Для сравнения нужно полное покрытие моделей"
        return result
    result["visibility_delta"] = round((a["visibility"] - b["visibility"]) * 100, 2)
    result["mentioned_delta"] = a["mentioned"] - b["mentioned"]
    if not a["sentiment"]["unknown"] and not b["sentiment"]["unknown"]:
        result["sentiment_delta"] = {
            "positive": a["sentiment"]["positive"] - b["sentiment"]["positive"],
            "neutral": a["sentiment"]["neutral"] - b["sentiment"]["neutral"],
            "negative": a["sentiment"]["negative"] - b["sentiment"]["negative"],
        }
    else:
        result["reason"] = "Тональность части упоминаний не определена"
    return result
