"""Prompt-first KPI analytics. Rates weight prompts equally inside each model.

Counts remain counts of logical terminal model results, not weighted estimates.
A period is UTC and the legacy fallback date is explicitly marked as approximate.
"""
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
from statistics import mean

from app.core.errors import ValidationError
from app.domain.analytics import SampleFilter, connection_key
from app.domain.answer_metrics import (
    ModelRowValue,
    brand_mention_paragraph,
    citation_metric,
)
from app.domain.seo_answer import answer_from_dict
from app.domain.site_fetch import canonical_host

VERSION = 'prompt-analytics-v1'
_DEFAULT_SAMPLE_FILTER = SampleFilter()


def _hash(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


@dataclass(frozen=True)
class Observation:
    prompt_id: str
    revision: int
    model_key: str
    name: str
    connection_id: str
    model: str
    group: str | None
    category: str | None
    context: str
    day: str
    legacy: bool
    success: bool
    mentioned: bool
    citation: bool | None
    paragraph: int | None
    execution_id: str

    @property
    def pair(self):
        return self.model_key, self.prompt_id

    @property
    def cohort(self):
        return self.model_key, self.prompt_id, self.revision, self.context


def observation(row) -> Observation:
    snapshot = row['snapshot']
    project = snapshot['project']
    query = project['queries'][0]
    connection = next((c for c in snapshot['connections']
                       if c['connection_id'] == row['connection_id']), None)
    if connection is None:
        raise ValidationError('Историческое подключение не найдено')
    success = row['status'] == 'success'
    mentioned = success and bool(row['brand_mentioned'])
    citation = paragraph = None
    if success:
        answer = answer_from_dict(row['evidence'])
        host = canonical_host(project['site_url'])
        subdomains = project.get('include_subdomains', True)
        value = ModelRowValue(row['connection_id'], 0, 'found', answer.text, seo_answer=answer)
        metric = citation_metric([value], row['connection_id'], host, subdomains)
        citation = bool(metric.successes) if metric.denominator else None
        if mentioned:
            paragraph = brand_mention_paragraph(answer.text, project['brand'], host,
                                                project.get('brand_aliases', []), subdomains)
    # Exclude mutable display names and scheduling/batch membership. Preserve
    # the actual brand matching rules and metric version in comparisons.
    context = _hash([project['brand'], project['site_url'],
                     sorted(project.get('brand_aliases', [])), project.get('include_subdomains', True),
                     snapshot.get('metric_version'), query['text'], query.get('group'), query.get('category')])
    return Observation(str(row['prompt_id']), row['prompt_revision'], connection_key(connection),
                       connection['name'], row['connection_id'], connection['model'], query.get('group'),
                       query.get('category'), context, row['day'].isoformat(), bool(row['legacy_imported']),
                       success, mentioned, citation, paragraph, str(row['execution_id']))


def selected(row: Observation, sample: SampleFilter) -> bool:
    group = row.group or 'Без группы'
    return ((sample.connection_id is None or sample.connection_id == row.connection_id)
            and (sample.model_key is None or sample.model_key == row.model_key)
            and (not sample.model_keys or row.model_key in sample.model_keys)
            and (sample.group is None or group == sample.group)
            and (not sample.groups or group in sample.groups)
            and (sample.category is None or sample.category == row.category))


def _average(values):
    return mean(values) if values else None


def _weighted(rows, value):
    pairs = defaultdict(list)
    for row in rows:
        item = value(row)
        if item is not None:
            pairs[row.pair].append(item)
    models = defaultdict(list)
    for (model, _), values in pairs.items():
        models[model].append(mean(values))
    return _average([mean(values) for values in models.values()])


def _rounded(value):
    return round(value, 4) if value is not None else None


def metrics(rows):
    success = sum(r.success for r in rows)
    mentions = sum(r.mentioned for r in rows)
    cited = [r.citation for r in rows if r.citation is not None]
    paragraphs = [r.paragraph for r in rows if r.paragraph is not None]
    return {'terminal_results': len(rows), 'executed_prompts': len({r.prompt_id for r in rows}),
                'executions': len({r.execution_id for r in rows}), 'successful_answers': success, 'brand_mentions': mentions,
                'visibility': _rounded(_weighted(rows, lambda r: r.mentioned if r.success else None)),
                'raw_visibility': _rounded(mentions / success if success else None),
                'citation_rate': _rounded(_weighted(rows, lambda r: r.citation)),
                'citation_eligible_answers': len(cited), 'cited_answers': sum(cited),
                'average_mention_paragraph': _rounded(_average(paragraphs)), 'mention_paragraph_count': len(paragraphs),
                'coverage': _rounded(success / len(rows) if rows else None),
                'legacy_results': sum(r.legacy for r in rows)}


def _cohort(rows, eligible):
    return {r.cohort for r in rows if eligible(r)}


def _delta(current, previous, metric, eligible, a, b, scale=1):
    left, right = _cohort(current, eligible), _cohort(previous, eligible)
    if not left or not right:
        return {'value': None, 'reason': 'no_eligible_results'}
    # A mix of prompt revisions or target contexts within a pair makes
    # even identical sets insufficient to assert stable comparability.
    if left != right or len({x[:2] for x in left}) != len(left):
        return {'value': None, 'reason': 'incompatible_cohort'}
    if a[metric] is None or b[metric] is None:
        return {'value': None, 'reason': 'no_eligible_results'}
    return {'value': round((a[metric] - b[metric]) * scale, 4), 'reason': None}


def dashboard(current, previous, start, end, sample=_DEFAULT_SAMPLE_FILTER):
    options = {r.model_key: r for r in current}
    groups = sorted({r.group or 'Без группы' for r in current})
    categories = sorted({r.category for r in current if r.category is not None})
    current = [r for r in current if selected(r, sample)]
    previous = [r for r in previous if selected(r, sample)]
    a, b = metrics(current), metrics(previous)
    duration = end - start + timedelta(days=1)
    model_rows, day_rows = defaultdict(list), defaultdict(list)
    for r in current:
        model_rows[r.model_key].append(r)
        day_rows[r.day].append(r)
    models = [dict(model_key=key, name=rows[-1].name, model=rows[-1].model,
                   connection_id=rows[-1].connection_id, **metrics(rows))
              for key, rows in sorted(model_rows.items())]
    timeline = []
    for offset in range(duration.days):
        day = (start + timedelta(days=offset)).isoformat()
        rows = day_rows[day]
        by_model = defaultdict(list)
        for r in rows:
            by_model[r.model_key].append(r)
        timeline.append({'date': day, 'metrics': metrics(rows),
                             'models': [dict(model_key=key, **metrics(by_model[key])) for key in sorted(model_rows)]})
    comparison = {
        'visibility_delta_pp': _delta(current, previous, 'visibility', lambda r: r.success, a, b, 100),
        'citation_delta_pp': _delta(current, previous, 'citation_rate', lambda r: r.citation is not None, a, b, 100),
        'mentions_delta': _delta(current, previous, 'brand_mentions', lambda r: r.success, a, b),
        'mention_paragraph_delta': _delta(current, previous, 'average_mention_paragraph',
                                          lambda r: r.paragraph is not None, a, b),
    }
    warnings = []
    if a['legacy_results'] or b['legacy_results']:
        warnings.append('legacy_measurement_date_used')
    if not current:
        warnings.append('no_terminal_results')
    if len({r.cohort for r in current}) != len({r.pair for r in current}):
        warnings.append('mixed_prompt_revisions_or_contexts')
    return {'analytics_version': VERSION, 'period': {'start_date': start, 'end_date': end, 'timezone': 'UTC'},
                'previous_period': {'start_date': start-duration, 'end_date': start-timedelta(days=1), 'timezone': 'UTC'},
                'metrics': a, 'previous_metrics': b, 'comparison': comparison, 'models': models, 'timeline': timeline,
                'options': {'models': [{'model_key': k, 'name': r.name, 'model': r.model, 'connection_id': r.connection_id}
                                     for k, r in sorted(options.items())], 'groups': groups, 'categories': categories},
                'warnings': warnings}
