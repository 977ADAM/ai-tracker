"""Export the explicit prompt-details contract without synthetic measurement IDs."""
import json

from app.domain.analytics_export import Table, flatten

METRICS = ('terminal_results', 'executed_prompts', 'executions', 'successful_answers', 'brand_mentions',
           'visibility', 'raw_visibility', 'citation_rate', 'citation_eligible_answers', 'cited_answers',
           'average_mention_paragraph', 'mention_paragraph_count', 'coverage', 'legacy_results')
SENTIMENT = tuple('sentiment.' + key for key in ('positive', 'neutral', 'negative', 'unknown', 'positive_sentiment'))


def prompt_export_tables(report):
    meta = flatten({k: report[k] for k in ('project_id', 'analytics_version', 'complete_only', 'period', 'filters')})
    meta = {k: json.dumps(v, ensure_ascii=False) if isinstance(v, list) else v for k, v in meta.items()}
    meta['warnings'] = '; '.join(report['warnings'])
    tables = [Table('metadata', tuple(meta), [meta]),
              Table('overview', METRICS + SENTIMENT, [flatten({**report['metrics'], 'sentiment': report['sentiment']})])]
    for key, columns in (
        ('prompts', ('prompt_id', 'revision', 'text', 'group', 'category') + METRICS + SENTIMENT),
        ('groups', ('group',) + METRICS + SENTIMENT),
        ('models', ('model_key', 'name', 'model', 'connection_id') + METRICS + SENTIMENT),
        ('competitors', ('brand', 'site_url', 'successful_answers', 'brand_mentions', 'visibility', 'raw_visibility', 'competitive_gap_pp')),
        ('sources', ('domain', 'answers', 'citations')),
        ('pages', ('url', 'answers', 'citations')),
        ('search', ('brand', 'site_url', 'is_project_site', 'region', 'depth', 'include_subdomains', 'search_key',
                    'terminal_results', 'successful', 'found', 'visibility', 'average_position')),
    ):
        tables.append(Table(key, columns, (flatten(row) for row in report[key])))
    return tables
