"""Offline cutover command: python -m app.service.prompt_history_sync --check|--apply.

Stop every application instance first. No provider calls are made. Both the
legacy engine and the prompt worker use the session lock checked here.
"""

from argparse import ArgumentParser
from importlib import import_module
import json
import os
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

from app.core.config import DATABASE_URL_VARIABLE, DEFAULT_DATABASE_URL, load_env_file

_REVISION = '0018_prompt_schedule'
_SUPPORTED_REVISIONS = {'0017_legacy_usage_links', _REVISION}


def _legacy_usage_report(db):
    # Do not sum search_cost_usd again: it can be part of cost_usd. Missing
    # prices are unknown, not zero. Each row represents a ledger entry, not
    # necessarily a distinct completed response.
    rows = db.execute(text("""
        SELECT CASE
            WHEN l.prompt_execution_id IS NULL THEN 'missing_execution'
            WHEN l.prompt_model_result_id IS NULL AND l.prompt_search_result_id IS NULL
                THEN 'missing_result'
            ELSE 'linked_result'
        END AS link_status,
        count(*) AS entries, count(u.cost_usd) AS priced_entries,
        sum(u.cost_usd) AS known_cost_usd
        FROM legacy_prompt_usage_links l JOIN api_usage u ON u.id=l.usage_id
        GROUP BY 1 ORDER BY 1
    """)).mappings().all()
    result = {r['link_status']: {
        'entries': r['entries'], 'priced_entries': r['priced_entries'],
        'known_cost_usd': str(r['known_cost_usd']) if r['known_cost_usd'] is not None else None,
    } for r in rows}
    expected = db.execute(text('SELECT count(*) FROM api_usage WHERE measurement_id IS NOT NULL')).scalar_one()
    if sum(r['entries'] for r in result.values()) != expected:
        raise RuntimeError('Legacy usage link count differs from the ledger')
    return result


def synchronize(db):
    """Run within a caller-owned transaction; never commit here."""
    if db.dialect.name != 'postgresql':
        raise RuntimeError('PostgreSQL is required')
    acquired = db.execute(text(
        'SELECT pg_try_advisory_xact_lock(730281, hashtext(current_schema()::text))'
    )).scalar_one()
    if not acquired:
        raise RuntimeError('Stop all application instances before synchronizing history')
    versions = db.execute(text('SELECT version_num FROM alembic_version')).scalars().all()
    if versions in (['0019_drop_measurement_storage'], ['0020_cascade_project_usage']):
        raise RuntimeError('History already retired by 0019; no source tables remain')
    if len(versions) != 1 or versions[0] not in _SUPPORTED_REVISIONS:
        raise RuntimeError(f'Expected Alembic revision {_REVISION}; upgrade first')
    importer = import_module('migrations.versions.0015_import_prompt_history')
    counts = importer.import_history(db)
    # The importer has locked source and destination tables. Also stabilize
    # the financial ledger for the reconciliation; never mutate it.
    db.execute(text('LOCK TABLE api_usage IN SHARE ROW EXCLUSIVE MODE'))
    return {
        'history': dict(zip(('batches', 'executions', 'model_results', 'search_results'), counts, strict=True)),
        'legacy_usage': _legacy_usage_report(db),
    }


def run_sync(engine, *, apply):
    with engine.connect() as db:
        with db.begin() as tx:
            report = synchronize(db)
            if not apply:
                tx.rollback()
    return {'mode': 'applied' if apply else 'checked_rolled_back', **report}


def _sqlalchemy_url(dsn):
    for prefix in ('postgresql://', 'postgres://'):
        if dsn.startswith(prefix):
            return 'postgresql+psycopg://' + dsn[len(prefix):]
    return dsn


def main(argv=None):
    parser = ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check', action='store_true', help='Import and verify, then roll back')
    mode.add_argument('--apply', action='store_true', help='Import, verify and commit')
    args = parser.parse_args(argv)
    load_env_file()
    dsn = (os.environ.get(DATABASE_URL_VARIABLE) or '').strip() or DEFAULT_DATABASE_URL
    engine = None
    try:
        engine = create_engine(_sqlalchemy_url(dsn), poolclass=NullPool, hide_parameters=True)
        report = run_sync(engine, apply=args.apply)
    except RuntimeError as exc:
        print(f'History synchronization failed: {exc}', file=sys.stderr)
        return 1
    except (SQLAlchemyError, ImportError) as exc:
        # Driver exceptions can contain DSNs or query values. Do not log them.
        print(f'History synchronization failed: {type(exc).__name__}', file=sys.stderr)
        return 1
    finally:
        if engine is not None:
            engine.dispose()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
