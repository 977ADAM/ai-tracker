"""Read-only project analytics over a single request-local snapshot."""

from contextlib import nullcontext
from dataclasses import replace

from app.core.errors import ValidationError
from app.domain.analytics import (
    ANALYTICS_VERSION,
    Rollup,
    SampleFilter,
    exact_sources,
    filtered_report,
    mention_paragraph_totals,
    percentage_gap,
    sample_signature,
)
from tests.legacy.analytics_repository import AnalyticsFilter, AnalyticsRepository
from tests.legacy.measurement_repository import SUMMARY_METRIC_VERSION


class AnalyticsService:
    def __init__(self, repository: AnalyticsRepository):
        self.repository = repository

    def list_series(self, project_id: str) -> list:
        return self.repository.list_series(project_id)

    def report(self, project_id: str, filters: AnalyticsFilter, *,
               sample: SampleFilter | None = None, include_sources: bool = False) -> dict:
        """Read all pages, evidence and costs from one PostgreSQL snapshot."""
        with self._snapshot(project_id) as reader:
            return AnalyticsService(reader)._report(project_id, filters, sample=sample,
                                                     include_sources=include_sources)

    def _snapshot(self, project_id: str):
        # In-memory repositories used by service tests need no database transaction.
        if isinstance(self.repository, AnalyticsRepository):
            return self.repository.snapshot(project_id)
        return nullcontext(self.repository)

    def dashboard(self, project_id: str, filters: AnalyticsFilter, *, sample: SampleFilter) -> dict:
        """Report and available filters from the same snapshot, without cross-request caching."""
        with self._snapshot(project_id) as reader:
            service = AnalyticsService(reader)
            series = service.list_series(project_id)
            report = service._report(project_id, filters, sample=sample, include_sources=True,
                                     series=series, include_options=True)
            return {**report, 'series': series}

    def _report(self, project_id: str, filters: AnalyticsFilter, *,
                sample: SampleFilter | None = None, include_sources: bool = False,
                series: list | None = None, include_options: bool = False) -> dict:
        if sample is None:
            sample = SampleFilter()
        if type(include_sources) is not bool:
            raise ValidationError('Некорректный фильтр источников')
        if series is None:
            series = self.list_series(project_id)
        key = filters.series_key
        if key is not None and not any(s['series_key'] == key for s in series):
            raise ValidationError('Серия замеров не найдена')
        if key is None:
            key = next((s['series_key'] for s in series if s['completed_count']), None)
            if key is None and not filters.complete_only and series:
                key = series[0]['series_key']

        rollup = Rollup()
        # The unfiltered options use whole-measurement aggregates already read
        # for the filtered report. Do not query or build a second report.
        options = Rollup() if include_options and sample.active else None
        options_signature = None
        options_error = None
        points = []
        warnings = set()
        total = excluded_incomplete = excluded_sample = included = 0
        signature = None
        paragraph_sum = paragraph_count = 0
        paragraph_timeline = []
        cursor = None
        if key is not None:
            # Read terminal history to count exclusions accurately. Repository
            # pages remain bounded; only summarized timeline points are retained.
            scope = replace(filters, series_key=key, complete_only=False)
            while True:
                page = self.repository.read_page(project_id, scope, cursor)
                selected = []
                selected_connections = set()
                for item in page['items']:
                    report = item['report']
                    if item['series_key'] != key:
                        raise ValidationError('Получена несопоставимая серия замеров')
                    total += 1
                    complete = report['status'] == 'completed' and not report['incomplete']
                    if filters.complete_only and not complete:
                        excluded_incomplete += 1
                        continue
                    if options is not None and options_error is None:
                        full_signature = sample_signature(report['snapshot'], SampleFilter())
                        if options_signature is None:
                            options_signature = full_signature
                        elif options_signature != full_signature:
                            options_error = 'Серия содержит несопоставимые наборы вариантов фильтров'
                        if options_error is None:
                            options.add(report['snapshot'], report['aggregates'])
                    indexes, connections = sample.select(report['snapshot'])
                    if sample.active and (not indexes or not connections):
                        excluded_sample += 1
                        continue
                    selected.append((report, complete))
                    if sample.model_filtered:
                        selected_connections.update(c['connection_id'] for c in connections)
                ids = [r['id'] for r, _ in selected]
                evidence = None
                if ids and (sample.active or include_sources):
                    # model_key includes the saved connection ID. Resolve it from
                    # the selected snapshots, then push the exact predicate to SQL.
                    connection_id = sample.connection_id
                    if connection_id is None and sample.model_filtered and len(selected_connections) == 1:
                        connection_id = next(iter(selected_connections))
                    evidence = self.repository.read_evidence(
                        project_id, ids, connection_id=connection_id,
                        group=sample.group, category=sample.category,
                        **({"include_searches": False} if not sample.active else {}),
                    )
                costs = self.repository.read_costs(project_id, ids) if ids and not sample.active else {}
                for report, complete in selected:
                    id = report['id']
                    snapshot, aggregates = report['snapshot'], report['aggregates']
                    model_rows = evidence['models'][id] if evidence is not None else []
                    if sample.active:
                        snapshot, aggregates, model_rows = filtered_report(
                            report, sample, model_rows, evidence['searches'][id],
                        )
                    current_signature = sample_signature(snapshot, sample)
                    if signature is None:
                        signature = current_signature
                    elif current_signature != signature:
                        # The global series ignores connection IDs and some label
                        # spelling. Exact filters can produce unequal samples.
                        raise ValidationError('Фильтр объединяет несопоставимые наборы; уточните модель или период')
                    sources = exact_sources(snapshot, model_rows) if include_sources else []
                    if include_options:
                        total_paragraphs, located = mention_paragraph_totals(snapshot, model_rows)
                        paragraph_sum += total_paragraphs
                        paragraph_count += located
                        paragraph_timeline.append((report['created_at'], id,
                                                   total_paragraphs / located if located else None))
                    rollup.add(snapshot, aggregates, sources)
                    point = Rollup()
                    point.add(snapshot, aggregates, details=False)
                    point_cost = None
                    if not sample.active:
                        rollup.ledger.add(costs[id], aggregates)
                        point.ledger.add(costs[id], aggregates)
                        point_cost = point.ledger.result(point.counts.mentioned)
                    breakdown = point.breakdowns(False, details=False)
                    points.append({'measurement_id': id, 'created_at': report['created_at'],
                                   'status': report['status'], 'complete': complete,
                                   'metrics': point.metrics(), 'models': breakdown['models'],
                                   'competitors': breakdown['competitors'], 'cost': point_cost})
                    included += 1
                    if not complete:
                        warnings.add('incomplete_measurements')
                cursor = page['cursor']
                if cursor is None:
                    break

        points.sort(key=lambda p: (p['created_at'], p['measurement_id']))
        for index, point in enumerate(points):
            self._add_delta(point, points[index - 1] if index else None)
        if excluded_sample:
            warnings.add('sample_not_present_in_some_measurements')
        if excluded_incomplete:
            warnings.add('incomplete_measurements_excluded')
        if not included:
            warnings.add('no_measurements')
        cost = None if sample.active else rollup.ledger.result(rollup.counts.mentioned)
        if sample.active:
            warnings.add('cost_not_available_for_filtered_sample')
        elif cost['status'] != 'recorded' and included:
            warnings.add('ledger_cost_incomplete')
        if sample.model_filtered:
            warnings.add('search_metrics_not_filtered_by_model')
        if rollup.duplicate_brand_names:
            warnings.add('duplicate_brand_names_in_competitors')
        if rollup.counts.sentiment['unknown']:
            warnings.add('unknown_sentiment')
        result = {'project_id': project_id, 'metric_version': SUMMARY_METRIC_VERSION,
                'analytics_version': ANALYTICS_VERSION, 'series_key': key,
                'period': {'start_date': filters.start_date.isoformat(),
                           'end_date': filters.end_date.isoformat(), 'timezone': 'UTC'},
                'filters': {'complete_only': filters.complete_only, 'connection_id': sample.connection_id,
                            'model_key': sample.model_key, 'group': sample.group, 'category': sample.category,
                            'include_sources': include_sources, 'model_keys': list(sample.model_keys),
                            'groups': list(sample.groups)},
                'measurements': {'total': total, 'included': included,
                                 'excluded': excluded_incomplete + excluded_sample,
                                 'excluded_incomplete': excluded_incomplete, 'excluded_sample': excluded_sample},
                'metrics': rollup.metrics(), 'cost': cost, 'timeline': points,
                **rollup.breakdowns(include_sources), 'warnings': sorted(warnings)}
        if include_options:
            choices = options.breakdowns(False) if options is not None else result
            result['option_models'] = choices['models'] if options_error is None else []
            result['option_prompts'] = choices['prompts'] if options_error is None else []
            result['option_error'] = options_error
            result['sample_signature'] = signature
            result['average_mention_paragraph'] = paragraph_sum / paragraph_count if paragraph_count else None
            result['mention_paragraph_count'] = paragraph_count
            result['mention_paragraph_timeline'] = [value for _, _, value in sorted(paragraph_timeline)]
        return result

    @staticmethod
    def _add_delta(point: dict, previous: dict | None) -> None:
        point['previous_id'] = previous['measurement_id'] if previous else None
        point['visibility_delta_pp'] = point['citation_delta_pp'] = point['positive_sentiment_delta_pp'] = None
        point['comparison_reason'] = None
        if previous is None:
            point['comparison_reason'] = 'first_measurement_in_period'
            return
        if not point['complete'] or not previous['complete']:
            point['comparison_reason'] = 'incomplete_measurement'
            return
        a, b = point['metrics'], previous['metrics']
        point['visibility_delta_pp'] = percentage_gap(a['brand_mentions'], a['successful_answers'],
                                                     b['brand_mentions'], b['successful_answers'])
        point['citation_delta_pp'] = percentage_gap(a['citation']['successes'], a['citation']['denominator'],
                                                   b['citation']['successes'], b['citation']['denominator'])
        if not a['sentiment']['unknown'] and not b['sentiment']['unknown']:
            point['positive_sentiment_delta_pp'] = percentage_gap(
                a['sentiment']['positive'], a['brand_mentions'],
                b['sentiment']['positive'], b['brand_mentions'],
            )
        if point['visibility_delta_pp'] is None:
            point['comparison_reason'] = 'no_successful_answers'
