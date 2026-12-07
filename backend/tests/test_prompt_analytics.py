from dataclasses import replace
from datetime import date

import pytest

from app.api.schemas.prompt_analytics import PromptDashboard
from app.domain.analytics import SampleFilter
from app.domain.prompt_analytics import Observation, dashboard, metrics, observation

START = date(2026, 12, 1)
END = date(2026, 12, 3)


def row(**kwargs):
    return replace(Observation('p1', 1, 'a', 'A', 'a', 'model-a', 'g1', 'cat', 'context',
                               '2026-12-01', False, True, True, True, 2, 'e1'), **kwargs)


def test_equal_prompt_and_model_weights():
    rows = [row()] * 100 + [row(prompt_id='p2', mentioned=False)]
    assert metrics(rows)['visibility'] == .5
    assert metrics(rows)['raw_visibility'] == round(100/101, 4)
    rows.append(row(model_key='b', mentioned=False))
    assert metrics(rows)['visibility'] == .25


def test_empty_failed_and_zero_distinguished():
    assert metrics([])['visibility'] is None
    failed = metrics([row(success=False, mentioned=False, citation=None, paragraph=None)])
    assert failed['coverage'] == 0
    assert failed['visibility'] is None
    assert metrics([row(mentioned=False, paragraph=None)])['visibility'] == 0


def test_citation_denominator_and_paragraph():
    result = metrics([row(), row(citation=None, paragraph=None), row(citation=False, paragraph=4)])
    assert result['citation_eligible_answers'] == 2
    assert result['citation_rate'] == .5
    assert result['average_mention_paragraph'] == 3


def test_filters_and_gaps_and_contract():
    current = [row(), row(model_key='b', group='g2'), row(model_key='c', group='g3')]
    result = dashboard(current, [], START, END, SampleFilter(model_keys=('a','b'), groups=('g1','g3')))
    assert result['metrics']['terminal_results'] == 1
    assert result['options']['groups'] == ['g1','g2','g3']
    assert result['timeline'][1]['models'][0]['visibility'] is None
    PromptDashboard.model_validate(dict(project_id='p', complete_only=False, **result))


def test_comparison_same_cohort():
    result = dashboard([row()], [row(day='2026-11-30', mentioned=False, paragraph=None)], START, END)
    assert result['comparison']['visibility_delta_pp'] == {'value': 100, 'reason': None}
    assert result['comparison']['mention_paragraph_delta']['value'] is None
    assert result['previous_period']['start_date'] == date(2026, 11, 28)


@pytest.mark.parametrize('change', [{'revision': 2}, {'context': 'different'}, {'model_key': 'b'}, {'prompt_id': 'p2'}])
def test_comparison_rejects_changed_cohort(change):
    result = dashboard([row(**change)], [row()], START, END)
    assert result['comparison']['visibility_delta_pp']['reason'] == 'incompatible_cohort'


def test_mixed_versions_and_legacy_warning():
    rows = [row(legacy=True), row(revision=2)]
    result = dashboard(rows, rows, START, END)
    assert 'legacy_measurement_date_used' in result['warnings']
    assert 'mixed_prompt_revisions_or_contexts' in result['warnings']
    assert result['comparison']['visibility_delta_pp']['value'] is None


def test_saved_evidence():
    snapshot = {'project': {'brand': 'Brand', 'site_url': 'https://example.com', 'queries': [{'text': 'prompt'}]},
                    'connections': [{'connection_id': 'a', 'name': 'A', 'model': 'm'}], 'metric_version': 'v'}
    saved = {'snapshot': snapshot, 'execution_id': 'e1', 'prompt_id': 'p', 'prompt_revision': 1, 'connection_id': 'a', 'status': 'success',
                 'brand_mentioned': True, 'day': START, 'legacy_imported': True,
                 'evidence': {'text': 'Intro\n\nBrand', 'answer_mode': 'plain', 'search_status': 'not_requested',
                               'search_results': [], 'citations': [], 'model': 'm', 'search_calls': None}}
    # Use the actual persisted answer mode vocabulary.
    from app.domain.seo_answer import ANSWER_MODES
    saved['evidence']['answer_mode'] = next(iter(ANSWER_MODES))
    item = observation(saved)
    assert item.paragraph == 2 and item.citation is None and item.legacy
