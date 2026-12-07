"""Pure historical analytics over saved measurement reports (ANL-003).

Never average shares. Keep integer numerators/denominators until presentation,
keep unknown costs distinct from zero and never infer recommendation rank.
"""

import json
from collections import Counter
from collections.abc import Sequence
from copy import deepcopy
from dataclasses import dataclass, field
from decimal import Decimal, localcontext
from hashlib import sha256
from typing import TypedDict

from app.core.errors import ValidationError
from app.domain.answer_metrics import (
    ModelRowValue,
    brand_mention_paragraph,
    source_counts,
)
from app.domain.matching import normalize_text
from app.domain.measurement_report import build_measurement_report
from app.domain.project_types import (
    Aggregates,
    ConnectionSnapshot,
    MeasurementDraft,
    MeasurementSnapshot,
    ModelReportRow,
    ProjectQuery,
    SearchReportRow,
    SourceMetric,
)
from app.domain.seo_answer import answer_from_dict
from app.domain.site_fetch import canonical_host

ANALYTICS_VERSION = 'analytics-v1'
SENTIMENTS = ('positive', 'neutral', 'negative', 'unknown')
POSITIONS = ('first', 'early', 'late', 'absent', 'ahead')


class MeasurementCost(TypedDict):
    attempts: int
    priced_attempts: int
    unknown_attempts: int
    unpriced_attempts: int
    started_attempts: int
    known_cost_usd: Decimal | None
    recorded_model_successes: int
    recorded_sentiment_successes: int
    recorded_search_successes: int


def ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def percentage_gap(a: int, b: int, c: int, d: int) -> float | None:
    return round((a / b - c / d) * 100, 2) if b and d else None


def _hash(value: object) -> str:
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def connection_key(connection: ConnectionSnapshot) -> str:
    """Stable across display-name edits, not ID or configuration replacements."""
    return _hash({k: v for k, v in connection.items() if k != 'name'})


def query_key(query: ProjectQuery) -> tuple[str, str, str]:
    return (normalize_text(query['text']), query.get('category') or '',
            normalize_text(query.get('group') or ''))


def brand_key(brand: str) -> str:
    # The existing matcher ignores internal spacing as well as case.
    return normalize_text(brand).replace(' ', '')


def competitor_key(brand: str, site_url: str) -> tuple[str, str]:
    return brand_key(brand), canonical_host(site_url) if site_url else ''


@dataclass(frozen=True)
class SampleFilter:
    connection_id: str | None = None
    model_key: str | None = None
    group: str | None = None
    category: str | None = None
    model_keys: tuple[str, ...] = ()
    groups: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for value in (self.connection_id, self.model_key, self.group, self.category):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValidationError('Некорректный фильтр аналитики')

        for singular, values in ((self.model_key, self.model_keys), (self.group, self.groups)):
            if (not isinstance(values, tuple) or len(values) > 50
                    or any(not isinstance(v, str) or not v.strip() for v in values)
                    or len(set(values)) != len(values) or (singular is not None and values)):
                raise ValidationError('Некорректный множественный фильтр аналитики')

    @property
    def active(self) -> bool:
        return bool(self.model_keys or self.groups or any(v is not None for v in (self.connection_id, self.model_key, self.group, self.category)))

    @property
    def model_filtered(self) -> bool:
        return self.connection_id is not None or self.model_key is not None or bool(self.model_keys)

    def select(self, snapshot: MeasurementSnapshot) -> tuple[list[int], list[ConnectionSnapshot]]:
        indexes = [i for i, q in enumerate(snapshot['project']['queries'])
                   if (self.group is None or (q.get('group') or 'Без группы') == self.group)
                   and (not self.groups or (q.get('group') or 'Без группы') in self.groups)
                   and (self.category is None or q.get('category') == self.category)]
        connections = [c for c in snapshot['connections']
                       if (self.connection_id is None or c['connection_id'] == self.connection_id)
                       and (self.model_key is None or connection_key(c) == self.model_key)
                       and (not self.model_keys or connection_key(c) in self.model_keys)]
        return indexes, connections


def sample_signature(snapshot: MeasurementSnapshot, filters: SampleFilter) -> str:
    # Global samples inherit the repository comparison_key (which deliberately
    # ignores display labels and IDs). Filtered model samples require exact IDs
    # and configurations; prompt identity follows the existing normalization.
    configs = [connection_key(c) if filters.model_filtered else
               _hash({k: v for k, v in c.items() if k not in ('name', 'connection_id')})
               for c in snapshot['connections']]
    return _hash([sorted(configs), sorted(query_key(q) for q in snapshot['project']['queries'])])


def filtered_report(report: MeasurementDraft, filters: SampleFilter,
                    models: Sequence[ModelReportRow], searches: Sequence[SearchReportRow]
                    ) -> tuple[MeasurementSnapshot, Aggregates, list[ModelReportRow]]:
    """Rebuild metrics using the existing report builder on the exact sample.

    Planned counts are derived from saved settings, not the number of returned
    rows. Remap query indexes without mutating persisted snapshots or evidence.
    Yandex rows follow prompt filters only, never model selection.
    """
    original = report['snapshot']
    indexes, connections = filters.select(original)
    mapping = {old: new for new, old in enumerate(indexes)}
    ids = {c['connection_id'] for c in connections}
    snapshot = deepcopy(original)
    snapshot['project']['queries'] = [deepcopy(original['project']['queries'][i]) for i in indexes]
    snapshot['connections'] = deepcopy(connections)
    snapshot['project']['connection_ids'] = [c['connection_id'] for c in connections]
    model_rows = [{**r, 'query_index': mapping[r['query_index']]} for r in models
                  if r['query_index'] in mapping and r['connection_id'] in ids]
    search_rows = [{**r, 'query_index': mapping[r['query_index']]} for r in searches
                   if r.get('query_index') in mapping]
    return snapshot, build_measurement_report(snapshot, model_rows, search_rows), model_rows


def exact_sources(snapshot: MeasurementSnapshot, rows: Sequence[ModelReportRow]) -> list[SourceMetric]:
    values = [ModelRowValue(r['connection_id'], r['query_index'], 'found', r.get('answer'),
                           seo_answer=answer_from_dict(r['evidence']))
              for r in rows if r['status'] == 'success' and r.get('evidence')]
    project = snapshot['project']
    return source_counts(values, canonical_host(project['site_url']),
                         project.get('include_subdomains', True), limit=None)


def mention_paragraph_totals(snapshot: MeasurementSnapshot, rows: Sequence[ModelReportRow]) -> tuple[int, int]:
    """Return exact sum and count for successful answers with a located mention."""
    project = snapshot['project']
    host = canonical_host(project['site_url'])
    total = count = 0
    for row in rows:
        text = row.get('answer')
        if row['status'] != 'success' or not isinstance(text, str) or not text.strip():
            continue
        position = brand_mention_paragraph(text, project['brand'], host,
                                           project.get('brand_aliases', []),
                                           project.get('include_subdomains', True))
        if position is not None:
            total += position
            count += 1
    return total, count


@dataclass
class Share:
    successes: int = 0
    denominator: int = 0

    def add(self, value: dict) -> None:
        self.successes += value['successes']
        self.denominator += value['denominator']

    def result(self) -> dict:
        return {'successes': self.successes, 'denominator': self.denominator,
                'share': ratio(self.successes, self.denominator)}


@dataclass
class Counts:
    planned: int = 0
    successful: int = 0
    mentioned: int = 0
    sentiment: Counter = field(default_factory=Counter)
    citation: Share = field(default_factory=Share)
    positions: dict[str, Share] = field(default_factory=lambda: {k: Share() for k in POSITIONS})

    def add(self, metric: dict, planned: int) -> None:
        self.planned += planned
        self.successful += metric['successful']
        self.mentioned += metric['mentioned']
        self.sentiment.update(metric['sentiment'])

    def add_model_details(self, model: dict) -> None:
        self.citation.add(model['citation'])
        for key in POSITIONS:
            self.positions[key].add(model['position'][key])

    def result(self) -> dict:
        known = sum(self.sentiment[k] for k in SENTIMENTS if k != 'unknown')
        return {'planned_answers': self.planned, 'successful_answers': self.successful,
                'brand_mentions': self.mentioned, 'visibility': ratio(self.mentioned, self.successful),
                'coverage': ratio(self.successful, self.planned),
                'sentiment': {k: self.sentiment[k] for k in SENTIMENTS},
                'positive_sentiment': ratio(self.sentiment['positive'], known),
                'citation_rate': ratio(self.citation.successes, self.citation.denominator),
                'citation': self.citation.result(),
                'position': {k: v.result() for k, v in self.positions.items()}}


@dataclass
class LedgerTotals:
    measurements: int = 0
    missing_measurements: int = 0
    attempts: int = 0
    priced_attempts: int = 0
    unknown_attempts: int = 0
    unpriced_attempts: int = 0
    started_attempts: int = 0
    known: Decimal | None = None
    missing_success_records: int = 0

    def add(self, cost: MeasurementCost, aggregates: Aggregates | None = None) -> None:
        self.measurements += 1
        self.missing_measurements += int(cost['attempts'] == 0)
        if aggregates is not None:
            # Detect even partially missing historical accounting when successful
            # outcomes have no matching successful ledger entry. Unrecorded failed
            # calls are not reconstructible, so this is a lower-bound check.
            expected = {
                'recorded_model_successes': aggregates['successful'],
                'recorded_sentiment_successes': sum(aggregates['sentiment'][k] for k in SENTIMENTS if k != 'unknown'),
                'recorded_search_successes': max((s['successful'] for s in aggregates['search']), default=0),
            }
            self.missing_success_records += sum(max(0, n - cost[k]) for k, n in expected.items())
        for k in ('attempts', 'priced_attempts', 'unknown_attempts', 'unpriced_attempts', 'started_attempts'):
            setattr(self, k, getattr(self, k) + cost[k])
        if cost['known_cost_usd'] is not None:
            with localcontext() as ctx:
                ctx.prec = 60
                self.known = (self.known if self.known is not None else Decimal(0)) + cost['known_cost_usd']

    def result(self, mentions: int) -> dict:
        complete = bool(self.measurements and not self.missing_measurements and self.attempts
                        and self.attempts == self.priced_attempts and not self.started_attempts
                        and not self.missing_success_records
                        and self.known is not None)
        # Complete refers only to the recorded ledger, not proof that no call
        # was ever omitted before instrumentation or after an accounting failure.
        total = self.known if complete else None
        with localcontext() as ctx:
            ctx.prec = 60
            per_mention = total / mentions if total is not None and mentions else None
        return {'status': 'recorded' if complete else 'partial' if self.attempts else 'unavailable',
                'known_cost_usd': self.known, 'cost_usd': total, 'cost_per_mention_usd': per_mention,
                'attempts': self.attempts, 'priced_attempts': self.priced_attempts,
                'unknown_attempts': self.unknown_attempts, 'unpriced_attempts': self.unpriced_attempts,
                'started_attempts': self.started_attempts, 'missing_measurements': self.missing_measurements,
                'missing_success_records': self.missing_success_records}


@dataclass
class Rollup:
    counts: Counts = field(default_factory=Counts)
    models: dict = field(default_factory=dict)
    competitors: dict = field(default_factory=dict)
    prompts: dict = field(default_factory=dict)
    groups: dict = field(default_factory=dict)
    sources: dict = field(default_factory=dict)
    search: dict = field(default_factory=dict)
    ledger: LedgerTotals = field(default_factory=LedgerTotals)
    duplicate_brand_names: bool = False

    def add(self, snapshot: MeasurementSnapshot, aggregates: Aggregates,
            sources: Sequence[SourceMetric] = (), *, details: bool = True) -> None:
        self.counts.add(aggregates, aggregates['planned'])
        connections = {c['connection_id']: c for c in snapshot['connections']}
        for model in aggregates['models']:
            c = connections[model['connection_id']]
            key = connection_key(c)
            _, counts = self.models.setdefault(key, ({'model_key': key,
                'connection_id': c['connection_id'], 'name': c['name'], 'kind': c['kind'],
                'model': c['model'], 'answer_mode': c['answer_mode']}, Counts()))
            counts.add(model, model['planned'])
            counts.add_model_details(model)
            self.counts.add_model_details(model)
        project = snapshot['project']
        own_names = {brand_key(name) for name in (project['brand'], *project.get('brand_aliases', []))}
        seen_rivals = set()
        for rival in aggregates['competitors']:
            key = brand_key(rival['brand'])
            # The same name at several websites is one brand for name-based
            # visibility. Self/alias duplicates are not competing brands.
            if key in seen_rivals or key in own_names:
                self.duplicate_brand_names = True
                continue
            seen_rivals.add(key)
            _, counts = self.competitors.setdefault(key, ({'brand': rival['brand'],
                'site_url': rival['site_url']}, Share()))
            counts.add({'successes': rival['mentioned'], 'denominator': rival['successful']})
        if not details:
            return
        model_count = len(connections)
        for query in aggregates['queries']:
            key = query_key(query)
            _, counts = self.prompts.setdefault(key, ({k: query.get(k) for k in ('text', 'category', 'group')}, Counts()))
            counts.add(query, model_count)
            group = query.get('group') or 'Без группы'
            _, counts = self.groups.setdefault(normalize_text(group), ({'name': group}, Counts()))
            counts.add(query, model_count)
        for source in sources:
            counts = self.sources.setdefault(source['domain'], Counter())
            counts.update({'answers': source['answers'], 'citations': source['citations']})
        seen_sites = set()
        for index, site in enumerate(aggregates['search']):
            # Search positions are site-based, unlike the mention metrics.
            key = (index == 0, *competitor_key(site['brand'], site['site_url']))
            if key in seen_sites:
                continue
            seen_sites.add(key)
            item = self.search.setdefault(key, {'brand': site['brand'], 'site_url': site['site_url'], 'is_project_site': index == 0,
                                               'successful': 0, 'found': 0, 'position_sum': 0})
            item['successful'] += site['successful']
            item['found'] += site['found']
            if site['average_position'] is not None:
                # Stored search mean is unrounded, based on integer ranks within the configured search depth.
                item['position_sum'] += round(site['average_position'] * site['found'])

    def metrics(self) -> dict:
        mentions = self.counts.mentioned
        total = mentions + sum(counts.successes for _, counts in self.competitors.values())
        return {**self.counts.result(), 'share_of_voice': ratio(mentions, total),
                'share_of_voice_denominator': total}

    def breakdowns(self, include_sources: bool, *, details: bool = True) -> dict:
        total = self.counts.mentioned + sum(counts.successes for _, counts in self.competitors.values())
        competitors = [{**label, 'successful_answers': v.denominator, 'brand_mentions': v.successes,
                        'visibility': ratio(v.successes, v.denominator), 'share_of_voice': ratio(v.successes, total),
                        'competitive_gap_pp': percentage_gap(self.counts.mentioned, self.counts.successful,
                                                             v.successes, v.denominator)}
                       for label, v in self.competitors.values()]
        # Prompts/groups don't have position/citation evidence in cached reports;
        # omit these metrics instead of pretending their denominators are zero.
        def visibility_breakdown(items: dict) -> list[dict]:
            return [{**label, **{k: v for k, v in counts.result().items()
                                 if k not in ('position', 'citation', 'citation_rate')}}
                    for label, counts in items.values()]
        return {'models': [{**label, **v.result()} for label, v in self.models.values()],
                'competitors': competitors, 'prompts': visibility_breakdown(self.prompts) if details else [],
                'groups': visibility_breakdown(self.groups) if details else [],
                'sources': sorted(({'domain': domain, **counts} for domain, counts in self.sources.items()),
                                  key=lambda x: (-x['answers'], -x['citations'], x['domain'])) if include_sources else None,
                'search': [{**{k: v for k, v in x.items() if k != 'position_sum'},
                            'visibility': ratio(x['found'], x['successful']),
                            'average_position': round(x['position_sum'] / x['found'], 2) if x['found'] else None}
                           for x in self.search.values()]}
