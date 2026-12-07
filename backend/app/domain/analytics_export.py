"""Dependency-free, read-only tabular analytics exports (ANL-011).

CSV has a section discriminator and a union of stable column names. XLSX uses
one worksheet per section. Shares are fractions, deltas are percentage points,
and USD decimals are text in XLSX (never converted to binary floats).
"""

import csv
import io
import json
import math
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

from app.core.errors import ValidationError

CSV_TYPE = 'text/csv'
XLSX_TYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_XML_BYTES = 64 * 1024 * 1024
MAX_EXCEL_ROWS = 1_048_576
MAX_EXCEL_TEXT = 32_767

VISIBILITY = ('planned_answers', 'successful_answers', 'brand_mentions', 'visibility',
              'coverage', 'sentiment.positive', 'sentiment.neutral', 'sentiment.negative',
              'sentiment.unknown', 'positive_sentiment')
DETAILED = VISIBILITY + ('citation_rate',) + tuple(
    f'{field}.{part}' for field in ('citation', 'position.first', 'position.early',
                                   'position.late', 'position.absent', 'position.ahead')
    for part in ('successes', 'denominator', 'share')
)
METRICS = DETAILED + ('share_of_voice', 'share_of_voice_denominator')
COST = tuple('cost.' + name for name in (
    'status', 'known_cost_usd', 'cost_usd', 'cost_per_mention_usd', 'attempts',
    'priced_attempts', 'unknown_attempts', 'unpriced_attempts', 'started_attempts',
    'missing_measurements', 'missing_success_records',
))
MODELS = ('model_key', 'connection_id', 'name', 'kind', 'model', 'answer_mode') + DETAILED
COMPETITORS = ('brand', 'site_url', 'successful_answers', 'brand_mentions', 'visibility',
               'share_of_voice', 'competitive_gap_pp')
POINT = ('measurement_id', 'created_at', 'status', 'complete', 'previous_id',
         'visibility_delta_pp', 'citation_delta_pp', 'positive_sentiment_delta_pp',
         'comparison_reason')
METADATA = ('project_id', 'metric_version', 'analytics_version', 'series_key',
            'period.start_date', 'period.end_date', 'period.timezone', 'filters.complete_only',
            'filters.connection_id', 'filters.model_key', 'filters.group', 'filters.category',
            'filters.model_keys', 'filters.groups', 'filters.include_sources', 'measurements.total', 'measurements.included',
            'measurements.excluded', 'measurements.excluded_incomplete',
            'measurements.excluded_sample', 'warnings', 'share_unit', 'delta_unit', 'money_unit')


@dataclass(frozen=True)
class Table:
    name: str
    columns: tuple[str, ...]
    rows: Iterable[dict]


def flatten(value: dict, prefix: str = '') -> dict:
    result = {}
    for key, item in value.items():
        name = prefix + key
        if isinstance(item, dict):
            result.update(flatten(item, name + '.'))
        else:
            result[name] = item
    return result


def _point_rows(points: list[dict], key: str):
    for point in points:
        for row in point[key]:
            yield {'measurement_id': point['measurement_id'], 'created_at': point['created_at'],
                   **flatten(row)}


def _timeline_rows(points: list[dict]):
    for point in points:
        yield {**{key: point[key] for key in POINT}, **flatten(point['metrics']),
               **flatten({'cost': point['cost']})}


def _source_rows(report: dict):
    denominator = report['metrics']['citation']['denominator']
    for source in report['sources']:
        answers = source['answers']
        yield {**source, 'web_answers': denominator,
               'frequency': answers / denominator if 0 < denominator and 0 <= answers <= denominator else None}


def export_tables(report: dict) -> list[Table]:
    """Accept only the public, schema-validated report, not raw database rows."""
    meta = flatten({key: report[key] for key in (
        'project_id', 'metric_version', 'analytics_version', 'series_key', 'period',
        'filters', 'measurements',
    )})
    for field in ('filters.model_keys', 'filters.groups'):
        meta[field] = json.dumps(meta.get(field, []), ensure_ascii=False)
    meta.update(warnings='; '.join(report['warnings']), share_unit='fraction_0_to_1',
                delta_unit='percentage_points', money_unit='USD_exact_text_in_xlsx')
    points = report['timeline']
    return [
        Table('Metadata', METADATA, [meta]),
        Table('Overview', METRICS + COST, [{**flatten(report['metrics']), **flatten({'cost': report['cost']})}]),
        Table('Timeline', POINT + METRICS + COST, _timeline_rows(points)),
        Table('Models', MODELS, (flatten(row) for row in report['models'])),
        Table('Competitors', COMPETITORS, report['competitors']),
        Table('Sources', ('domain', 'answers', 'citations', 'web_answers', 'frequency'), _source_rows(report)),
        Table('Yandex', ('brand', 'site_url', 'is_project_site', 'successful', 'found', 'visibility',
                         'average_position'), report['search']),
        Table('Prompts', ('text', 'category', 'group') + VISIBILITY, (flatten(row) for row in report['prompts'])),
        Table('Groups', ('name',) + VISIBILITY, (flatten(row) for row in report['groups'])),
        Table('Timeline models', ('measurement_id', 'created_at') + MODELS, _point_rows(points, 'models')),
        Table('Timeline competitors', ('measurement_id', 'created_at') + COMPETITORS, _point_rows(points, 'competitors')),
    ]


# Only these fields are trusted exact decimal strings from the Pydantic schema.
MONEY = frozenset(('cost.known_cost_usd', 'cost.cost_usd', 'cost.cost_per_mention_usd'))
DECIMAL_TEXT = re.compile(r'^-?\d+(?:\.\d+)?$')
FORMULA_PREFIX = frozenset('=+-@＝＋－＠\t\r\n')


def _dangerous_text(value: str) -> bool:
    # Spreadsheet importers may ignore leading spaces, BOM and control characters.
    for char in value:
        if char in FORMULA_PREFIX:
            return True
        if not (char.isspace() or unicodedata.category(char) in ('Cc', 'Cf')):
            return False
    return False


def csv_value(column: str, value):
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, str):
        if column in MONEY and DECIMAL_TEXT.fullmatch(value):
            return value
        return "'" + value if _dangerous_text(value) else value
    if isinstance(value, (int, float, Decimal)) and math.isfinite(value):
        return str(value)
    raise ValidationError('Некорректное значение в отчёте')


def _too_large():
    return ValidationError('Отчёт слишком большой. Сократите период или уточните фильтры.')


def csv_bytes(tables: list[Table]) -> bytes:
    columns = tuple(dict.fromkeys(column for table in tables for column in table.columns))
    result = io.BytesIO()
    result.write(b'\xef\xbb\xbf')  # UTF-8 BOM for Excel and Cyrillic.
    line = io.StringIO(newline='')
    writer = csv.writer(line, quoting=csv.QUOTE_ALL, lineterminator='\r\n')

    def emit(values):
        writer.writerow(values)
        encoded = line.getvalue().encode('utf-8')
        if result.tell() + len(encoded) > MAX_FILE_BYTES:
            raise _too_large()
        result.write(encoded)
        line.seek(0)
        line.truncate()

    emit(('section', *columns))
    for table in tables:
        for row in table.rows:
            emit((table.name, *(csv_value(column, row.get(column)) for column in columns)))
    return result.getvalue()


MAIN = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PACKAGE_REL = 'http://schemas.openxmlformats.org/package/2006/relationships'
CONTENT_TYPES = 'http://schemas.openxmlformats.org/package/2006/content-types'
XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
OOXML_ESCAPE = re.compile(r'_(?=[xX][0-9a-fA-F]{4}_)')


def _xml_text(value: str) -> str:
    # Excel's text limit is measured in UTF-16 code units. Never silently truncate.
    if len(value.encode('utf-16-le', errors='surrogatepass')) // 2 > MAX_EXCEL_TEXT:
        raise ValidationError('Значение слишком длинное для XLSX. Используйте CSV.')
    # Escape literal Excel escape sequences, then encode disallowed XML code points.
    value = OOXML_ESCAPE.sub('_x005F_', value)
    value = ''.join(f'_x{ord(c):04X}_' if (ord(c) < 32 and c not in '\t\n') or
                    0xD800 <= ord(c) <= 0xDFFF or ord(c) in (0xFFFE, 0xFFFF) else c for c in value)
    return escape(value)


def _column_name(index: int) -> str:
    name = ''
    while index:
        index, rest = divmod(index - 1, 26)
        name = chr(65 + rest) + name
    return name


def _cell(address: str, value, style: int = 0) -> str:
    styled = f' s="{style}"' if style else ''
    if value is None:
        return ''
    if isinstance(value, bool):
        return f'<c r="{address}"{styled} t="b"><v>{int(value)}</v></c>'
    if isinstance(value, (int, float)) and math.isfinite(value):
        # Excel stores only 15 significant decimal digits; huge counts stay text.
        if not isinstance(value, int) or abs(value) < 10**15:
            return f'<c r="{address}"{styled} t="n"><v>{value}</v></c>'
        value = str(value)
    if isinstance(value, Decimal):
        value = format(value, 'f')
    if not isinstance(value, str):
        raise ValidationError('Некорректное значение в отчёте')
    # Inline strings are never formulas, hyperlinks, or external relationships.
    return f'<c r="{address}"{styled} t="inlineStr"><is><t xml:space="preserve">{_xml_text(value)}</t></is></c>'


def _width(column: str) -> int:
    if column in ('text', 'site_url', 'warnings'):
        return 64
    if column in MONEY or column in ('model_key', 'series_key', 'created_at'):
        return 36
    return max(16, min(40, len(column) + 3))


def _metric_style(column: str) -> int:
    return 2 if column in ('visibility', 'coverage', 'positive_sentiment', 'citation_rate',
                           'share_of_voice', 'frequency', 'raw_visibility', 'sentiment.positive_sentiment') or column.endswith('.share') else 0


def xlsx_bytes(tables: list[Table]) -> bytes:
    result = io.BytesIO()
    total_xml = 0
    with ZipFile(result, 'w', compression=ZIP_DEFLATED, compresslevel=6) as book:
        overrides = ''.join(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(1, len(tables) + 1)
        )
        book.writestr('[Content_Types].xml', XML + f'<Types xmlns="{CONTENT_TYPES}">'
                      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                      '<Default Extension="xml" ContentType="application/xml"/>'
                      '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                      '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                      + overrides + '</Types>')
        book.writestr('_rels/.rels', XML + f'<Relationships xmlns="{PACKAGE_REL}">'
                      f'<Relationship Id="rId1" Type="{REL}/officeDocument" Target="xl/workbook.xml"/>'
                      '</Relationships>')
        book.writestr('xl/workbook.xml', XML + f'<workbook xmlns="{MAIN}" xmlns:r="{REL}"><bookViews><workbookView/></bookViews><sheets>'
                      + ''.join(f'<sheet name="{table.name}" sheetId="{i}" r:id="rId{i}"/>'
                                for i, table in enumerate(tables, 1)) + '</sheets></workbook>')
        book.writestr('xl/_rels/workbook.xml.rels', XML + f'<Relationships xmlns="{PACKAGE_REL}">'
                      + ''.join(f'<Relationship Id="rId{i}" Type="{REL}/worksheet" Target="worksheets/sheet{i}.xml"/>'
                                for i in range(1, len(tables) + 1))
                      + f'<Relationship Id="rId{len(tables) + 1}" Type="{REL}/styles" Target="styles.xml"/>'
                      + '</Relationships>')
        book.writestr('xl/styles.xml', XML + f'<styleSheet xmlns="{MAIN}">'
                      '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
                      '<font><b/><color rgb="FFFFFFFF"/><sz val="11"/><name val="Calibri"/></font></fonts>'
                      '<fills count="3"><fill><patternFill patternType="none"/></fill>'
                      '<fill><patternFill patternType="gray125"/></fill>'
                      '<fill><patternFill patternType="solid"><fgColor rgb="FF24344B"/><bgColor indexed="64"/></patternFill></fill></fills>'
                      '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
                      '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
                      '<cellXfs count="3"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
                      '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
                      '<xf numFmtId="10" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/></cellXfs>'
                      '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')
        for i, table in enumerate(tables, 1):
            with book.open(f'xl/worksheets/sheet{i}.xml', 'w') as sheet:
                def write(text: str):
                    nonlocal total_xml
                    data = text.encode('utf-8')
                    total_xml += len(data)
                    if total_xml > MAX_XML_BYTES:
                        raise _too_large()
                    sheet.write(data)

                write(XML + f'<worksheet xmlns="{MAIN}"><sheetViews><sheetView workbookViewId="0">'
                      '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
                      '</sheetView></sheetViews><cols>' + ''.join(
                          f'<col min="{j}" max="{j}" width="{_width(column)}" customWidth="1"/>'
                          for j, column in enumerate(table.columns, 1)) + '</cols><sheetData>')
                names = tuple(_column_name(j) for j in range(1, len(table.columns) + 1))
                write('<row r="1">' + ''.join(_cell(f'{name}1', column, 1) for name, column in zip(names, table.columns)) + '</row>')
                row_number = 1
                for row_number, row in enumerate(table.rows, 2):
                    if row_number > MAX_EXCEL_ROWS:
                        raise _too_large()
                    write(f'<row r="{row_number}">' + ''.join(
                        _cell(f'{name}{row_number}', row.get(column), _metric_style(column)) for name, column in zip(names, table.columns)
                    ) + '</row>')
                write(f'</sheetData><autoFilter ref="A1:{names[-1]}{row_number}"/></worksheet>')
            if result.tell() > MAX_FILE_BYTES:
                raise _too_large()
    if result.tell() > MAX_FILE_BYTES:
        raise _too_large()
    return result.getvalue()
