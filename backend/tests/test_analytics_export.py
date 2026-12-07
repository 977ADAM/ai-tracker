"""The export writer is tested without PostgreSQL or spreadsheet dependencies."""

import csv
import io
from decimal import Decimal
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from app.api.schemas.analytics import AnalyticsExportReport
from app.core.errors import ValidationError
from app.domain import analytics_export as writer
from app.domain.analytics import Rollup
from tests.test_analytics_domain import draft, ledger, row, snapshot

EXACT = '0.000000000000000000012345678901'
NS = {'s': writer.MAIN}


def export_report():
    snap = snapshot()
    snap['project']['queries'][0]['text'] = '=1+1; "тест"\nновая строка'
    rows = [row(i, c['connection_id'], 'Brand Rival', sentiment='positive',
                urls=['https://external.example/a'])
            for i in range(2) for c in snap['connections']]
    saved = draft(snap=snap, rows=rows)
    rollup = Rollup()
    rollup.add(snap, saved['aggregates'], [{'domain': 'external.example', 'answers': 4, 'citations': 4}])
    rollup.ledger.add(ledger(EXACT, attempts=4, priced=4, model_successes=4), saved['aggregates'])
    metrics = rollup.metrics()
    cost = rollup.ledger.result(metrics['brand_mentions'])
    breakdown = rollup.breakdowns(True)
    point = {'measurement_id': 'm', 'created_at': saved['created_at'], 'status': 'completed',
             'complete': True, 'metrics': metrics, 'cost': cost,
             'models': breakdown['models'], 'competitors': breakdown['competitors'],
             'previous_id': None, 'visibility_delta_pp': None, 'citation_delta_pp': None,
             'positive_sentiment_delta_pp': None, 'comparison_reason': 'first_measurement_in_period'}
    raw = {'project_id': 'p', 'metric_version': 'project-metrics-v2', 'analytics_version': 'analytics-v1',
           'series_key': 's', 'period': {'start_date': '2026-11-01', 'end_date': '2026-11-30', 'timezone': 'UTC'},
           'filters': {'complete_only': True, 'connection_id': None, 'model_key': None, 'group': None,
                       'category': None, 'include_sources': True},
           'measurements': {'total': 1, 'included': 1, 'excluded': 0, 'excluded_incomplete': 0,
                            'excluded_sample': 0}, 'warnings': ['test_warning'],
           'metrics': metrics, 'cost': cost, 'timeline': [point], **breakdown,
           'private': 'do-not-export'}
    return AnalyticsExportReport.model_validate(raw).model_dump(mode='json')


def parse_csv(content):
    return list(csv.DictReader(io.StringIO(content.decode('utf-8-sig'), newline='')))


def test_csv_all_sections_and_exact_money():
    report = export_report()
    data = writer.csv_bytes(writer.export_tables(report))
    assert data.startswith(b'\xef\xbb\xbf')
    rows = parse_csv(data)
    assert {row['section'] for row in rows} == {table.name for table in writer.export_tables(report)}
    overview = next(row for row in rows if row['section'] == 'Overview')
    assert overview['cost.known_cost_usd'] == EXACT
    assert overview['visibility'] == '1.0'
    source = next(row for row in rows if row['section'] == 'Sources')
    assert source['frequency'] == '1.0' and source['web_answers'] == '4'
    meta = rows[0]
    assert meta['series_key'] == 's' and meta['period.end_date'] == '2026-11-30'
    assert meta['warnings'] == 'test_warning'
    assert 'do-not-export' not in data.decode()
    prompt = next(row for row in rows if row['section'] == 'Prompts')
    assert prompt['text'] == "'" + report['prompts'][0]['text']


@pytest.mark.parametrize('text', ['=1+1', '+cmd', '-2+3', '@SUM(1)', '\tfoo', '\rfoo', '\nfoo',
                                  '  =1', '\ufeff=1', '\u200b+1', '＝1', '＋1', '－1', '＠1'])
def test_csv_formula_prefixes(text):
    assert writer.csv_value('text', text) == "'" + text


def test_csv_null_zero_and_trusted_money():
    assert writer.csv_value('visibility', None) == ''
    assert writer.csv_value('visibility', 0) == '0'
    assert writer.csv_value('competitive_gap_pp', -10.5) == '-10.5'
    assert writer.csv_value('cost.cost_usd', EXACT) == EXACT
    assert writer.csv_value('cost.cost_usd', '=1') == "'=1"
    assert writer.csv_value('text', '-2') == "'-2"
    assert writer.csv_value('text', 'safe') == 'safe'


def _sheet_rows(book, index):
    root = ET.fromstring(book.read(f'xl/worksheets/sheet{index}.xml'))
    assert not root.findall('.//s:f', NS)
    return root.findall('s:sheetData/s:row', NS)


def _xlsx_cell(row, column):
    return row.find(f"s:c[@r='{column}{row.attrib['r']}']", NS)


def test_xlsx_all_sheets_no_formulas_and_precise_strings():
    report = export_report()
    tables = writer.export_tables(report)
    data = writer.xlsx_bytes(tables)
    with ZipFile(io.BytesIO(data)) as book:
        assert book.testzip() is None
        root = ET.fromstring(book.read('xl/workbook.xml'))
        assert [node.attrib['name'] for node in root.findall('s:sheets/s:sheet', NS)] == [t.name for t in tables]
        for i in range(1, len(tables) + 1):
            assert _sheet_rows(book, i)
        overview = _sheet_rows(book, 2)[1]
        money_col = writer._column_name(tables[1].columns.index('cost.known_cost_usd') + 1)
        money = _xlsx_cell(overview, money_col)
        assert money.attrib['t'] == 'inlineStr'
        assert money.find('s:is/s:t', NS).text == EXACT
        vis = _xlsx_cell(overview, writer._column_name(tables[1].columns.index('visibility') + 1))
        assert vis.attrib['t'] == 'n' and float(vis.find('s:v', NS).text) == 1
        prompt = _xlsx_cell(_sheet_rows(book, 8)[1], 'A')
        assert prompt.attrib['t'] == 'inlineStr'
        assert prompt.find('s:is/s:t', NS).text == report['prompts'][0]['text']
        assert not any('externalLink' in name for name in book.namelist())


def test_xlsx_null_and_zero_with_xml_escaping():
    table = writer.Table('Test', ('a', 'b', 'c', 'd'), [{'a': None, 'b': 0, 'c': '<&\x01_x0020_', 'd': Decimal(EXACT)}])
    with ZipFile(io.BytesIO(writer.xlsx_bytes([table]))) as book:
        row = _sheet_rows(book, 1)[1]
        assert _xlsx_cell(row, 'A') is None
        assert _xlsx_cell(row, 'B').find('s:v', NS).text == '0'
        assert _xlsx_cell(row, 'C').find('s:is/s:t', NS).text == '<&_x0001__x005F_x0020_'
        assert _xlsx_cell(row, 'D').find('s:is/s:t', NS).text == EXACT


def test_empty_sections_keep_headers_and_missing_cost_stays_blank():
    report = export_report()
    report.update(cost=None, sources=[], timeline=[])
    rows = parse_csv(writer.csv_bytes(writer.export_tables(report)))
    assert next(row for row in rows if row['section'] == 'Overview')['cost.cost_usd'] == ''
    with ZipFile(io.BytesIO(writer.xlsx_bytes(writer.export_tables(report)))) as book:
        assert len(_sheet_rows(book, 3)) == len(_sheet_rows(book, 6)) == 1


def test_limits_reject_without_truncation(monkeypatch):
    table = writer.Table('Test', ('text',), [{'text': 'a' * 100}])
    monkeypatch.setattr(writer, 'MAX_FILE_BYTES', 40)
    with pytest.raises(ValidationError, match='слишком большой'):
        writer.csv_bytes([table])
    with pytest.raises(ValidationError, match='слишком большой'):
        writer.xlsx_bytes([table])
    monkeypatch.setattr(writer, 'MAX_FILE_BYTES', 1024 * 1024)
    monkeypatch.setattr(writer, 'MAX_EXCEL_TEXT', 5)
    with pytest.raises(ValidationError, match='слишком длинное'):
        writer.xlsx_bytes([table])


def test_sources_are_not_truncated_to_top_twenty():
    report = export_report()
    report['sources'] = [{'domain': f'source-{i}.example', 'answers': 1, 'citations': 2} for i in range(35)]
    rows = parse_csv(writer.csv_bytes(writer.export_tables(report)))
    assert len([row for row in rows if row['section'] == 'Sources']) == 35
    with ZipFile(io.BytesIO(writer.xlsx_bytes(writer.export_tables(report)))) as book:
        assert len(_sheet_rows(book, 6)) == 36


def test_export_preserves_multiple_filter_values():
    import json
    report = export_report()
    report['filters']['model_keys'] = ['a' * 64, 'b' * 64]
    report['filters']['groups'] = ['A, B', 'Без группы']
    meta = parse_csv(writer.csv_bytes(writer.export_tables(report)))[0]
    assert json.loads(meta['filters.model_keys']) == report['filters']['model_keys']
    assert json.loads(meta['filters.groups']) == report['filters']['groups']
