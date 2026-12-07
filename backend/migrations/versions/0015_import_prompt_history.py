"""Copy terminal measurement history into prompt-centric tables.

The legacy tables remain the source of truth until the engine is switched.
Run again in the final cutover transaction to copy subsequent measurements.
No external requests, synthetic completion times, or duplicated usage entries.
"""

import json
from collections import Counter, defaultdict
from datetime import datetime
from uuid import UUID, uuid5

from alembic import context, op
from sqlalchemy import text

revision = "0015_import_prompt_history"
down_revision = "0014_prompt_executions"
branch_labels = None
depends_on = None

_NAMESPACE = UUID("a1222bcf-a9bc-4fa2-94da-a6f44b986d24")
_PARENT_TERMINAL = {"completed", "failed", "cancelled", "interrupted"}
_RESULT_TERMINAL = {"success", "error", "cancelled", "interrupted"}
_SENTIMENT_TERMINAL = {"not_applicable", "completed", "unknown", "cancelled", "interrupted"}
_JSON_COLUMNS = {"snapshot", "evidence", "sentiment", "documents"}


def _id(*parts):
    return uuid5(_NAMESPACE, json.dumps(parts, ensure_ascii=False, separators=(",", ":")))


def _signature(query):
    value = (query["text"], query.get("category"), query.get("group"))
    if not isinstance(value[0], str) or any(v is not None and not isinstance(v, str) for v in value[1:]):
        raise ValueError("Invalid historical prompt content")
    return value


def _match(query, revisions, candidates, duplicate):
    """Explicit identity must agree with the immutable content, never position."""
    signature = _signature(query)
    if "id" in query or "revision" in query:
        try:
            identity = (UUID(query["id"]), query["revision"])
            if type(identity[1]) is int and revisions.get(identity) == signature:
                return identity, "explicit_revision"
        except (KeyError, TypeError, ValueError, AttributeError):
            pass
        return None, "isolated"
    matches = candidates.get(signature, ())
    if not duplicate and len(matches) == 1:
        return matches[0], "unique_content"
    return None, "isolated"


def _time(value):
    if value is None:
        return None
    result = datetime.fromisoformat(value)
    if result.utcoffset() is None:
        raise ValueError("Legacy measurement timestamp has no timezone")
    return result


def _json(value, expected):
    if value is None:
        return None
    result = json.loads(value)
    if not isinstance(result, expected):
        raise TypeError("Unexpected legacy JSON shape")
    return result


def _execution_status(statuses):
    if "success" in statuses:
        return "completed"
    if statuses and all(s == "cancelled" for s in statuses):
        return "cancelled"
    if not statuses or "interrupted" in statuses:
        return "interrupted"
    return "failed"


def _rows(db, statement, **params):
    return db.execute(text(statement), params).mappings().all()


def _one(db, statement, **params):
    return db.execute(text(statement), params).mappings().one_or_none()


def _insert(db, table, rows):
    if not rows:
        return
    columns = list(rows[0])
    placeholders = [f"CAST(:{c} AS jsonb)" if c in _JSON_COLUMNS else f":{c}" for c in columns]
    params = [
        {k: json.dumps(v, ensure_ascii=False) if k in _JSON_COLUMNS and v is not None else v
         for k, v in row.items()} for row in rows
    ]
    db.execute(text(f"INSERT INTO {table} ({','.join(columns)}) VALUES ({','.join(placeholders)})"), params)


def _verify(actual, expected):
    """Compare every copied value, not just row counts (including JSON)."""
    if len(actual) != len(expected):
        raise ValueError("Imported row count mismatch")
    by_id = {r["id"]: r for r in actual}
    for wanted in expected:
        row = by_id.get(wanted["id"])
        if row is None or any(row[k] != v for k, v in wanted.items()):
            raise ValueError("Imported row differs from legacy source")


def _revision_index(db, project_id):
    rows = _rows(db, """
        SELECT r.prompt_id,r.revision,r.text,r.category,r.group_name,
               EXISTS (SELECT 1 FROM prompt_executions e WHERE e.prompt_id=r.prompt_id
                       AND e.legacy_imported AND e.snapshot->'_legacy'->>'identity_match'='isolated') AS isolated
        FROM prompt_revisions r JOIN project_prompts p ON p.id=r.prompt_id
        WHERE p.project_id=:project_id
    """, project_id=project_id)
    revisions = {}
    candidates = defaultdict(list)
    for r in rows:
        identity = (r["prompt_id"], r["revision"])
        signature = (r["text"], r["category"], r["group_name"])
        revisions[identity] = signature
        if not r["isolated"]:
            candidates[signature].append(identity)
    return revisions, candidates


def _archived_prompt(db, project_id, measurement_id, index, query):
    prompt_id = _id("archived-prompt", measurement_id, index)
    content, category, group = _signature(query)
    # These timestamps describe creation of the archive at migration time,
    # not creation of the original historical prompt.
    db.execute(text("""
        INSERT INTO project_prompts(id,project_id,position,text,category,group_name,archived_at)
        VALUES (:id,:project_id,NULL,:content,:category,:group,now())
    """), {"id": prompt_id, "project_id": project_id, "content": content, "category": category, "group": group})
    db.execute(text("""
        INSERT INTO prompt_revisions(prompt_id,revision,text,category,group_name)
        VALUES (:id,1,:content,:category,:group)
    """), {"id": prompt_id, "content": content, "category": category, "group": group})
    return prompt_id, 1


def _import_measurement(db, source):
    mid, project_id = source["id"], source["project_id"]
    snapshot = _json(source["snapshot_json"], dict)
    if "_legacy" in snapshot:
        raise ValueError("Reserved snapshot metadata already exists")
    queries = snapshot["project"]["queries"]
    connections = snapshot["connections"]
    if not isinstance(queries, list) or not isinstance(connections, list):
        raise TypeError("Invalid snapshot arrays")
    config = {c["connection_id"]: c for c in connections}
    if len(config) != len(connections):
        raise ValueError("Duplicate historical connection ID")
    signatures = Counter(_signature(q) for q in queries)
    created = _time(source["created_at"])
    finished = _time(source["finished_at"])
    if created is None or (finished is not None and finished < created):
        raise ValueError("Invalid legacy measurement interval")
    if source["status"] not in _PARENT_TERMINAL:
        raise ValueError("Finish or cancel legacy measurements before importing")
    batch_id = _id("batch", mid)
    batch = {"id": batch_id, "project_id": project_id, "trigger_type": "legacy", "status": source["status"],
                 "snapshot": {**snapshot, "_legacy": {"comparison_key": source["comparison_key"],
                          "estimate": _json(source["estimate_json"], dict)}},
                 "legacy_imported": True, "legacy_measurement_id": mid, "created_at": created,
                 "started_at": None, "finished_at": finished}
    previous = _one(db, "SELECT * FROM execution_batches WHERE legacy_measurement_id=:mid", mid=mid)
    if previous is not None:
        _verify([previous], [batch])
    else:
        _insert(db, "execution_batches", [batch])
        _verify(_rows(db, "SELECT * FROM execution_batches WHERE id=:id", id=batch_id), [batch])

    model_rows = _rows(db, "SELECT * FROM project_model_rows WHERE measurement_id=:mid", mid=mid)
    search_rows = _rows(db, "SELECT * FROM project_search_rows WHERE measurement_id=:mid", mid=mid)
    models, searches, statuses = [], [], defaultdict(list)
    for row in model_rows:
        index, connection = row["query_index"], row["connection_id"]
        if not 0 <= index < len(queries) or connection not in config:
            raise ValueError("Model result has no historical prompt or connection")
        if row["status"] not in _RESULT_TERMINAL or row["sentiment_status"] not in _SENTIMENT_TERMINAL:
            raise ValueError("Unfinished model or sentiment result in terminal measurement")
        c = config[connection]
        provider, model = c.get("provider_id") or c.get("kind"), c["model"]
        if not isinstance(provider, str) or not provider.strip() or not isinstance(model, str) or not model.strip():
            raise ValueError("Missing historical provider or model")
        if row["brand_mentioned"] not in (0, 1) or row["domain_mentioned"] not in (0, 1):
            raise ValueError("Invalid historical mention flag")
        models.append({"id": _id("model", mid, index, connection), "execution_id": _id("execution", mid, index),
                           "connection_id": connection, "provider": provider, "model": model, "attempt": 1,
                           "status": row["status"], "evidence": _json(row["evidence_json"], dict),
                           "brand_mentioned": bool(row["brand_mentioned"]), "domain_mentioned": bool(row["domain_mentioned"]),
                           "sentiment_status": row["sentiment_status"], "sentiment": _json(row["sentiment_json"], dict),
                           "error": row["error"], "sentiment_error": row["sentiment_error"], "legacy_imported": True,
                           "created_at": created, "started_at": None, "finished_at": None})
        statuses[index].append(row["status"])
    for row in search_rows:
        index = row["query_index"]
        if not 0 <= index < len(queries) or row["status"] not in _RESULT_TERMINAL:
            raise ValueError("Invalid or unfinished historical search result")
        searches.append({"id": _id("search", mid, index), "execution_id": _id("execution", mid, index),
                             "search_key": "yandex", "provider": "yandex", "attempt": 1, "status": row["status"],
                             "operation_id": row["operation_id"], "documents": _json(row["documents_json"], list),
                             "error": row["error"], "legacy_imported": True, "created_at": created,
                             "started_at": None, "finished_at": None})
        statuses[index].append(row["status"])

    revisions, candidates = _revision_index(db, project_id)
    existing = _rows(db, "SELECT * FROM prompt_executions WHERE batch_id=:batch", batch=batch_id)
    existing_by_index = {e["legacy_query_index"]: e for e in existing}
    executions = []
    for index, query in enumerate(queries):
        if previous is not None:
            old = existing_by_index.get(index)
            if old is None:
                raise ValueError("Missing imported execution")
            identity = (old["prompt_id"], old["prompt_revision"])
            if revisions.get(identity) != _signature(query):
                raise ValueError("Imported revision differs from historical content")
            match = old["snapshot"]["_legacy"]["identity_match"]
            if match not in {"explicit_revision", "unique_content", "isolated"}:
                raise ValueError("Unknown imported identity mapping")
        else:
            identity, match = _match(query, revisions, candidates, signatures[_signature(query)] > 1)
            if identity is None:
                identity = _archived_prompt(db, project_id, mid, index, query)
        execution_snapshot = {**snapshot, "project": {**snapshot["project"], "queries": [query]},
                              "_legacy": {"identity_match": match, "measurement_id": mid,
                                          "query_index": index, "time_basis": "measurement_created_at"}}
        executions.append({"id": _id("execution", mid, index), "project_id": project_id,
                               "prompt_id": identity[0], "prompt_revision": identity[1], "batch_id": batch_id,
                               "trigger_type": "legacy", "status": _execution_status(statuses[index]), "snapshot": execution_snapshot,
                               "legacy_imported": True, "legacy_query_index": index, "created_at": created,
                               "started_at": None, "finished_at": None})
    if previous is None:
        _insert(db, "prompt_executions", executions)
        _insert(db, "prompt_model_results", models)
        _insert(db, "prompt_search_results", searches)
    _verify(_rows(db, "SELECT * FROM prompt_executions WHERE batch_id=:batch", batch=batch_id), executions)
    for table, expected in (("prompt_model_results", models), ("prompt_search_results", searches)):
        _verify(_rows(db, f"SELECT r.* FROM {table} r JOIN prompt_executions e ON e.id=r.execution_id "
                     "WHERE e.batch_id=:batch", batch=batch_id), expected)
    return len(executions), len(models), len(searches)


def import_history(db):
    """Idempotent copy and verification in caller's PostgreSQL transaction.

    The application must be stopped. Lock legacy and target tables to prevent
    concurrent changes; this function never commits on its own.
    """
    db.execute(text("""LOCK TABLE projects, project_prompts, prompt_revisions,
        project_measurements, project_model_rows, project_search_rows,
        execution_batches, prompt_executions, prompt_model_results, prompt_search_results
        IN SHARE ROW EXCLUSIVE MODE"""))
    if _one(db, "SELECT id FROM project_measurements WHERE status IN ('queued','running') LIMIT 1"):
        raise RuntimeError("Finish or cancel all legacy measurements before importing prompt history")
    if _one(db, """SELECT b.id FROM execution_batches b
        LEFT JOIN project_measurements m ON m.id=b.legacy_measurement_id
        WHERE b.legacy_imported AND m.id IS NULL LIMIT 1"""):
        raise RuntimeError("An imported legacy measurement was deleted; reconcile before cutover")
    totals = [0, 0, 0, 0]
    after = None
    while True:
        rows = _rows(db, "SELECT * FROM project_measurements " +
                     ("WHERE id > :after " if after is not None else "") + "ORDER BY id LIMIT 100", **({"after": after} if after is not None else {}))
        if not rows:
            break
        for row in rows:
            try:
                counts = _import_measurement(db, row)
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                raise RuntimeError(f"Cannot import legacy measurement {row['id']}: {exc}") from exc
            totals[0] += 1
            for i, count in enumerate(counts, 1):
                totals[i] += count
        after = rows[-1]["id"]
    return tuple(totals)


def upgrade():
    if context.is_offline_mode():
        raise RuntimeError("0015 requires online PostgreSQL to validate and copy legacy history")
    import_history(op.get_bind())


def downgrade():
    # Imported copies may have been used by later code. Never erase them (or
    # their newly created archive identities) implicitly during downgrade.
    op.execute("LOCK TABLE execution_batches IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM execution_batches WHERE legacy_imported) THEN
                RAISE EXCEPTION 'Cannot downgrade 0015 after importing prompt history; restore a backup';
            END IF;
        END $$
    """)
