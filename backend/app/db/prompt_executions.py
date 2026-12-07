"""Durable prompt queue.

All queue mutations take the same short transaction advisory lock. Never hold
it during a network call. The dispatcher must own the existing engine
session lock before recovering/claiming jobs (no concurrent legacy engine).
"""

from dataclasses import asdict
from datetime import datetime
from uuid import UUID

from app.core.errors import ProjectRevisionConflict, RunConflict, RunNotFound, ValidationError
from app.db.budgets import require_budget
from app.db.project_storage import ProjectStorage, cursor_decode, cursor_encode, encode
from app.domain.prompt_queue import parent_status
from app.domain.projects import mentions_project_brand, mentions_project_domain
from app.domain.seo_answer import answer_from_dict
from app.domain.sentiment import parse_sentiment

_TABLES = {"model": "prompt_model_results", "search": "prompt_search_results"}


def _table(kind):
    if kind not in _TABLES:
        raise ValidationError("Неизвестный тип задания")
    return _TABLES[kind]


class PromptExecutionRepository(ProjectStorage):
    @staticmethod
    def _lock(db):
        db.execute("SELECT pg_advisory_xact_lock(730282, hashtext(current_schema()::text))")

    @staticmethod
    def _admit(db, project_id, project_revision):
        project = db.execute("SELECT revision FROM projects WHERE id=? FOR UPDATE", (project_id,)).fetchone()
        if project is None:
            raise RunNotFound("Проект не найден")
        if project["revision"] != project_revision:
            raise ProjectRevisionConflict("Проект изменился")
        require_budget(db, project_id)

    @staticmethod
    def _insert_execution(db, project_id, prompt_id, snapshot, batch_id=None, *, trigger_type="manual"):
        queries = snapshot["project"]["queries"]
        connections = snapshot["connections"]
        if (len(queries) != 1 or queries[0].get("id") != prompt_id
                or not connections or len({c["connection_id"] for c in connections}) != len(connections)):
            raise ValidationError("Некорректный снимок выполнения промпта")
        query = queries[0]
        prompt = db.execute("""SELECT revision,text,category,group_name FROM project_prompts
            WHERE project_id=? AND id=CAST(? AS UUID) AND archived_at IS NULL""", (project_id, prompt_id)).fetchone()
        if prompt is None:
            raise RunNotFound("Активный промпт не найден")
        if (prompt["revision"], prompt["text"], prompt["category"], prompt["group_name"]) != (
            query.get("revision"), query["text"], query.get("category"), query.get("group")
        ):
            raise ProjectRevisionConflict("Промпт изменился")
        execution_id = db.execute("""INSERT INTO prompt_executions
            (project_id,prompt_id,prompt_revision,trigger_type,snapshot,batch_id)
            VALUES (?,CAST(? AS UUID),?,?,?::jsonb,CAST(? AS UUID)) RETURNING id::text""",
            (project_id, prompt_id, prompt["revision"], trigger_type, encode(snapshot), batch_id)).fetchone()[0]
        for c in connections:
            db.execute("""INSERT INTO prompt_model_results(execution_id,connection_id,provider,model)
                VALUES (CAST(? AS UUID),?,?,?)""", (execution_id, c["connection_id"], c.get("provider_id") or c["kind"], c["model"]))
        if snapshot.get("yandex") is not None:
            db.execute("""INSERT INTO prompt_search_results(execution_id,search_key,provider)
                VALUES (CAST(? AS UUID),'yandex','yandex')""", (execution_id,))
        return execution_id

    def enqueue(self, project_id, project_revision, prompt_id, snapshot):
        """Store one validated, secret-free snapshot and its initial attempts."""
        with self.connection(True) as db:
            self._lock(db)
            self._admit(db, project_id, project_revision)
            return self._insert_execution(db, project_id, prompt_id, snapshot)

    @classmethod
    def insert_batch_rows(cls, db, project_id, snapshot, *, trigger_type="manual"):
        """Caller holds the queue/project locks and has checked admission."""
        queries = snapshot['project']['queries']
        identities = [q.get('id') for q in queries]
        if not identities or not all(identities) or len(set(identities)) != len(identities):
            raise ValidationError('Некорректный список промптов')
        batch_id = db.execute("""INSERT INTO execution_batches(project_id,trigger_type,snapshot)
            VALUES (?,?,?::jsonb) RETURNING id::text""", (project_id, trigger_type, encode(snapshot))).fetchone()[0]
        for query in queries:
            child = dict(snapshot, project=dict(snapshot['project'], queries=[query]))
            cls._insert_execution(db, project_id, query['id'], child, batch_id, trigger_type=trigger_type)
        return batch_id

    def enqueue_batch(self, project_id, project_revision, snapshot):
        """One transaction: either all selected prompts are queued or none."""
        with self.connection(True) as db:
            self._lock(db)
            self._admit(db, project_id, project_revision)
            return self.insert_batch_rows(db, project_id, snapshot)

    @staticmethod
    def _refresh_batch(db, batch_id):
        if batch_id is None:
            return
        batch = db.execute("SELECT status,started_at FROM execution_batches WHERE id=? AND NOT legacy_imported", (batch_id,)).fetchone()
        if batch is None or batch['status'] not in ('queued','running'):
            return
        states = [r[0] for r in db.execute("SELECT status FROM prompt_executions WHERE batch_id=?", (batch_id,))]
        status = parent_status(states, started=batch['started_at'] is not None)
        if status not in ('queued','running'):
            db.execute("""UPDATE execution_batches SET status=?,finished_at=GREATEST(clock_timestamp(),created_at,started_at)
                WHERE id=?""", (status, batch_id))

    def retry_attempt(self, execution_id, kind, attempt_id):
        """Explicit paid retry of a failed latest attempt, using the original snapshot.

        Preserve all previous results; never reopen cancelled or imported work.
        The queue lock serializes retry, claim, completion and batch cancellation.
        """
        table = _table(kind)
        target = 'connection_id' if kind == 'model' else 'search_key'
        with self.connection(True) as db:
            self._lock(db)
            row = db.execute(f"""SELECT r.*,e.project_id,e.batch_id,e.status AS parent_status,
                e.legacy_imported AS parent_legacy FROM {table} r JOIN prompt_executions e ON e.id=r.execution_id
                WHERE e.id=CAST(? AS UUID) AND r.id=CAST(? AS UUID)""", (execution_id, attempt_id)).fetchone()
            if row is None:
                raise RunNotFound('Попытка не найдена в выполнении')
            if (row['legacy_imported'] or row['parent_legacy'] or row['status'] not in ('error','interrupted')
                    or row['parent_status'] not in ('completed','failed','interrupted')):
                raise RunConflict('Повтор доступен только для неудачной попытки завершённого выполнения')
            latest = db.execute(f"SELECT max(attempt) FROM {table} WHERE execution_id=? AND {target}=?",
                                (row['execution_id'], row[target])).fetchone()[0]
            if row['attempt'] != latest:
                raise RunConflict('Можно повторить только последнюю попытку')
            if row['batch_id'] is not None:
                batch = db.execute('SELECT status FROM execution_batches WHERE id=?', (row['batch_id'],)).fetchone()
                if batch is None or batch['status'] == 'cancelled':
                    raise RunConflict('Групповой запуск отменён')
            if not db.execute('SELECT id FROM projects WHERE id=? FOR UPDATE', (row['project_id'],)).fetchone():
                raise RunNotFound('Проект не найден')
            require_budget(db, row['project_id'])
            if kind == 'model':
                new_id = db.execute("""INSERT INTO prompt_model_results(execution_id,connection_id,provider,model,attempt)
                    VALUES (?,?,?,?,?) RETURNING id::text""", (row['execution_id'],row[target],row['provider'],row['model'],latest+1)).fetchone()[0]
            else:
                new_id = db.execute("""INSERT INTO prompt_search_results(execution_id,search_key,provider,attempt)
                    VALUES (?,?,?,?) RETURNING id::text""", (row['execution_id'],row[target],row['provider'],latest+1)).fetchone()[0]
            db.execute("""UPDATE prompt_executions SET status='running',finished_at=NULL,
                started_at=COALESCE(started_at,GREATEST(clock_timestamp(),created_at)) WHERE id=?""", (row['execution_id'],))
            if row['batch_id'] is not None:
                db.execute("""UPDATE execution_batches SET status='running',finished_at=NULL,
                    started_at=COALESCE(started_at,GREATEST(clock_timestamp(),created_at)) WHERE id=?""", (row['batch_id'],))
            return {'id': new_id, 'execution_id': execution_id, 'kind': kind, 'attempt': latest+1}

    def claim(self, kind):
        """Mark one attempt sent *before* handing it to the caller. Never resend it.

        Only an exclusively owned dispatcher may call this. A crash between claim
        and dispatch deliberately leaves an uncertain attempt, not a retry.
        """
        table = _table(kind)
        with self.connection(True) as db:
            self._lock(db)
            row = db.execute(f"""SELECT r.*, e.project_id, e.snapshot, e.prompt_id, e.batch_id
                FROM {table} r JOIN prompt_executions e ON e.id=r.execution_id
                WHERE r.status='pending' AND NOT r.legacy_imported AND NOT e.legacy_imported
                    AND e.status IN ('queued','running')
                ORDER BY r.created_at,r.id LIMIT 1 FOR UPDATE OF r SKIP LOCKED""").fetchone()
            if row is None:
                return None
            started = db.execute(f"UPDATE {table} SET status='sent',started_at=GREATEST(clock_timestamp(),created_at) WHERE id=? RETURNING started_at", (row['id'],)).fetchone()[0]
            db.execute("""UPDATE prompt_executions SET status='running',started_at=GREATEST(clock_timestamp(),created_at)
                WHERE id=? AND status='queued'""", (row['execution_id'],))
            if row['batch_id'] is not None:
                db.execute("""UPDATE execution_batches SET status='running',started_at=GREATEST(clock_timestamp(),created_at)
                    WHERE id=? AND status='queued' AND NOT legacy_imported""", (row['batch_id'],))
            return dict(row) | {"status": "sent", "started_at": started, "id": str(row['id']), "execution_id": str(row['execution_id']), "prompt_id": str(row['prompt_id'])}

    @classmethod
    def _refresh(cls, db, execution_id):
        parent = db.execute("SELECT status,started_at,batch_id FROM prompt_executions WHERE id=?", (execution_id,)).fetchone()
        if parent is None or parent['status'] not in ('queued','running'):
            return
        # Earlier failed attempts remain in history, but only the latest attempt
        # per target contributes to the current execution outcome.
        states = [r[0] for r in db.execute("""SELECT status FROM (
            SELECT DISTINCT ON (connection_id) status FROM prompt_model_results
            WHERE execution_id=? ORDER BY connection_id,attempt DESC) m
            UNION ALL SELECT status FROM (
            SELECT DISTINCT ON (search_key) status FROM prompt_search_results
            WHERE execution_id=? ORDER BY search_key,attempt DESC) s""", (execution_id, execution_id))]
        states.extend(r[0] for r in db.execute("""SELECT sentiment_status FROM prompt_model_results
            WHERE execution_id=? AND status='success' AND sentiment_status IN ('pending','sent')""", (execution_id,)))
        status = parent_status(states, started=parent['started_at'] is not None)
        if status not in ('queued','running'):
            db.execute("""UPDATE prompt_executions SET status=?,finished_at=GREATEST(clock_timestamp(),created_at,started_at)
                WHERE id=?""", (status, execution_id))
            cls._refresh_batch(db, parent['batch_id'])

    def finish_model(self, attempt_id, answer, *, sentiment=None, error=None, defer_sentiment=False):
        """Persist evidence before classification when defer_sentiment is requested."""
        with self.connection(True) as db:
            self._lock(db)
            row = db.execute("""SELECT r.execution_id,e.snapshot FROM prompt_model_results r
                JOIN prompt_executions e ON e.id=r.execution_id WHERE r.id=CAST(? AS UUID) AND r.status='sent'
                AND e.status='running' AND NOT r.legacy_imported AND NOT e.legacy_imported""", (attempt_id,)).fetchone()
            if row is None:
                return False
            evidence = asdict(answer) if answer is not None else None
            if evidence is not None:
                answer_from_dict(evidence)
                p = row['snapshot']['project']
                brand = mentions_project_brand(answer.text, p)
                domain = mentions_project_domain(answer.text, p)
            else:
                brand = domain = None
            sentiment_value = asdict(sentiment) if sentiment is not None else None
            if sentiment is not None and (answer is None or not brand):
                raise ValidationError("Тональность без упоминания бренда")
            if sentiment_value is not None:
                parse_sentiment(sentiment_value, answer.text)
            sentiment_status = 'completed' if sentiment is not None else (('pending' if defer_sentiment else 'unknown') if brand else 'not_applicable')
            db.execute("""UPDATE prompt_model_results SET status=?, evidence=?::jsonb,
                brand_mentioned=?::boolean,domain_mentioned=?::boolean,sentiment_status=?,sentiment=?::jsonb,error=?,
                finished_at=GREATEST(clock_timestamp(),created_at,started_at) WHERE id=CAST(? AS UUID)""",
                ('success' if answer is not None else 'error', encode(evidence) if evidence is not None else None,
                 brand, domain, sentiment_status, encode(sentiment_value) if sentiment_value is not None else None, error, attempt_id))
            self._refresh(db, row['execution_id'])
            return True

    def claim_sentiment(self):
        with self.connection(True) as db:
            self._lock(db)
            row = db.execute("""SELECT r.*,e.project_id,e.snapshot FROM prompt_model_results r
                JOIN prompt_executions e ON e.id=r.execution_id
                WHERE r.status='success' AND r.sentiment_status='pending' AND e.status='running'
                AND NOT r.legacy_imported AND NOT e.legacy_imported
                ORDER BY r.created_at,r.id LIMIT 1 FOR UPDATE OF r SKIP LOCKED""").fetchone()
            if row is None:
                return None
            db.execute("UPDATE prompt_model_results SET sentiment_status='sent' WHERE id=?", (row['id'],))
            return dict(row) | {'id': str(row['id']), 'sentiment_status': 'sent'}

    def finish_sentiment(self, attempt_id, sentiment, *, error=None):
        with self.connection(True) as db:
            self._lock(db)
            row = db.execute("""SELECT r.execution_id,r.evidence FROM prompt_model_results r
                JOIN prompt_executions e ON e.id=r.execution_id WHERE r.id=CAST(? AS UUID)
                AND r.status='success' AND r.sentiment_status='sent' AND e.status='running'
                AND NOT r.legacy_imported AND NOT e.legacy_imported""", (attempt_id,)).fetchone()
            if row is None:
                return False
            value = asdict(sentiment) if sentiment is not None else None
            if value is not None:
                parse_sentiment(value, answer_from_dict(row['evidence']).text)
            db.execute("""UPDATE prompt_model_results SET sentiment_status=?,sentiment=?::jsonb,sentiment_error=?
                WHERE id=CAST(? AS UUID)""", ('completed' if value is not None else 'unknown',
                encode(value) if value is not None else None, error, attempt_id))
            self._refresh(db, row['execution_id'])
            return True

    def waiting_search(self):
        # Only the single exclusive dispatcher may poll an operation.
        with self.connection() as db:
            row = db.execute("""SELECT r.*,e.project_id,e.snapshot FROM prompt_search_results r
                JOIN prompt_executions e ON e.id=r.execution_id
                WHERE r.status='waiting' AND e.status='running' AND NOT r.legacy_imported
                AND NOT e.legacy_imported ORDER BY r.created_at,r.id LIMIT 1""").fetchone()
            return dict(row) | {'id': str(row['id'])} if row is not None else None

    def is_active(self, kind, attempt_id):
        table = _table('model' if kind == 'sentiment' else kind)
        state = ("r.status='success' AND r.sentiment_status='sent'" if kind == 'sentiment'
                 else "r.status IN ('sent','waiting')")
        with self.connection() as db:
            return db.execute(f"""SELECT 1 FROM {table} r JOIN prompt_executions e ON e.id=r.execution_id
                WHERE r.id=CAST(? AS UUID) AND {state} AND e.status='running'
                AND NOT r.legacy_imported AND NOT e.legacy_imported""",
                (attempt_id,)).fetchone() is not None

    def finish_search(self, attempt_id, documents, *, error=None):
        with self.connection(True) as db:
            self._lock(db)
            row = db.execute("""SELECT r.execution_id FROM prompt_search_results r
                JOIN prompt_executions e ON e.id=r.execution_id WHERE r.id=CAST(? AS UUID) AND r.status IN ('sent','waiting')
                AND e.status='running' AND NOT r.legacy_imported AND NOT e.legacy_imported""", (attempt_id,)).fetchone()
            if row is None:
                return False
            db.execute("""UPDATE prompt_search_results SET status=?,documents=?::jsonb,error=?,
                finished_at=GREATEST(clock_timestamp(),created_at,started_at) WHERE id=CAST(? AS UUID)""",
                ('success' if documents is not None else 'error', encode([asdict(d) for d in documents]) if documents is not None else None, error, attempt_id))
            self._refresh(db, row['execution_id'])
            return True

    def mark_search_waiting(self, attempt_id, operation_id):
        if not operation_id or not operation_id.strip():
            raise ValidationError("Отсутствует ID поисковой операции")
        with self.connection(True) as db:
            self._lock(db)
            return bool(db.execute("""UPDATE prompt_search_results r SET status='waiting',operation_id=?
                FROM prompt_executions e WHERE r.id=CAST(? AS UUID) AND r.execution_id=e.id AND r.status='sent'
                AND e.status='running' AND NOT r.legacy_imported AND NOT e.legacy_imported""",
                (operation_id, attempt_id)).rowcount)

    @classmethod
    def _cancel_execution(cls, db, execution_id, *, refresh_batch=True):
        row = db.execute("""UPDATE prompt_executions SET status='cancelled',
            finished_at=GREATEST(clock_timestamp(),created_at,started_at)
            WHERE id=CAST(? AS UUID) AND status IN ('queued','running') AND NOT legacy_imported
            RETURNING batch_id""", (execution_id,)).fetchone()
        if row is None:
            return False
        for table in _TABLES.values():
            db.execute(f"""UPDATE {table} SET status=CASE WHEN status='pending' THEN 'cancelled' ELSE 'interrupted' END,
                finished_at=GREATEST(clock_timestamp(),created_at,started_at)
                WHERE execution_id=CAST(? AS UUID) AND status IN ('pending','sent','waiting')""", (execution_id,))
        db.execute("""UPDATE prompt_model_results SET sentiment_status=CASE
            WHEN sentiment_status='pending' THEN 'cancelled' ELSE 'interrupted' END
            WHERE execution_id=CAST(? AS UUID) AND sentiment_status IN ('pending','sent')""", (execution_id,))
        if refresh_batch:
            cls._refresh_batch(db, row['batch_id'])
        return True

    def cancel(self, execution_id):
        with self.connection(True) as db:
            self._lock(db)
            return self._cancel_execution(db, execution_id)

    def cancel_batch(self, batch_id):
        with self.connection(True) as db:
            self._lock(db)
            changed = db.execute("""UPDATE execution_batches SET status='cancelled',
                finished_at=GREATEST(clock_timestamp(),created_at,started_at)
                WHERE id=CAST(? AS UUID) AND status IN ('queued','running') AND NOT legacy_imported""", (batch_id,)).rowcount
            if not changed:
                return False
            children = db.execute("SELECT id FROM prompt_executions WHERE batch_id=CAST(? AS UUID)", (batch_id,)).fetchall()
            for child in children:
                self._cancel_execution(db, str(child['id']), refresh_batch=False)
            return True

    @staticmethod
    def _costs(db, identity, *, batch=False):
        # One ledger row is counted once, including historical links. Never
        # infer a price for unknown calls or add search_cost_usd a second time.
        scope = 'e.batch_id' if batch else 'e.id'
        rows = db.execute(f"""WITH scoped AS (
            SELECT id,project_id FROM prompt_executions e WHERE {scope}=CAST(? AS UUID)
        ), linked AS (
            SELECT u.prompt_model_result_id AS model_id,u.prompt_search_result_id AS search_id,u.cost_usd
            FROM api_usage u JOIN scoped e ON e.id=u.prompt_execution_id AND e.project_id=u.project_id
            UNION ALL
            SELECT l.prompt_model_result_id,l.prompt_search_result_id,u.cost_usd
            FROM legacy_prompt_usage_links l JOIN scoped e ON e.id=l.prompt_execution_id
            JOIN api_usage u ON u.id=l.usage_id AND u.project_id=e.project_id
            WHERE u.prompt_execution_id IS NULL
        ) SELECT GROUPING(model_id,search_id) AS total,model_id,search_id,
            count(*) AS entries,count(cost_usd) AS priced_entries,sum(cost_usd) AS known_cost_usd
            FROM linked GROUP BY GROUPING SETS ((),(model_id,search_id))""", (identity,)).fetchall()
        total = {'entries': 0, 'priced_entries': 0, 'known_cost_usd': None}
        attempts = {}
        for row in rows:
            value = {'entries': row['entries'], 'priced_entries': row['priced_entries'],
                     'known_cost_usd': format(row['known_cost_usd'], 'f') if row['known_cost_usd'] is not None else None}
            if row['total']:
                total = value
            elif row['model_id'] is not None or row['search_id'] is not None:
                kind = 'model' if row['model_id'] is not None else 'search'
                attempts[(kind, str(row['model_id'] or row['search_id']))] = value
        return total, attempts

    def get_batch(self, batch_id):
        with self.connection() as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            row = db.execute("""SELECT id,project_id,trigger_type,status,legacy_imported,created_at,started_at,finished_at
                FROM execution_batches WHERE id=CAST(? AS UUID)""", (batch_id,)).fetchone()
            if row is None:
                raise RunNotFound('Групповой запуск не найден')
            children = db.execute("""SELECT e.id,e.prompt_id,e.prompt_revision,e.status,e.created_at,e.started_at,e.finished_at,v.text
                FROM prompt_executions e JOIN prompt_revisions v ON v.prompt_id=e.prompt_id AND v.revision=e.prompt_revision
                WHERE e.batch_id=CAST(? AS UUID) ORDER BY e.created_at,e.id""", (batch_id,)).fetchall()
            cost, _ = self._costs(db, batch_id, batch=True)
        return dict(row) | {'executions': [dict(c) for c in children], 'cost': cost}

    def list_batches(self, project_id, cursor=None, limit=20):
        if not 1 <= limit <= 100:
            raise ValidationError('Некорректный размер страницы')
        args = [project_id]
        where = ''
        if cursor:
            try:
                value = cursor_decode(cursor)
                if not isinstance(value, list) or len(value) != 3 or not all(isinstance(v, str) for v in value):
                    raise ValueError
                scope, timestamp, identity = value
                time = datetime.fromisoformat(timestamp)
                if scope != project_id or time.tzinfo is None:
                    raise ValueError
                args.extend((time, str(UUID(identity))))
            except (ValueError, TypeError, AttributeError) as exc:
                raise ValidationError('Некорректная страница истории') from exc
            where = 'AND (created_at,id)<(?,CAST(? AS UUID))'
        with self.connection() as db:
            if not db.execute('SELECT 1 FROM projects WHERE id=?', (project_id,)).fetchone():
                raise RunNotFound('Проект не найден')
            rows = db.execute(f"""SELECT id,project_id,trigger_type,status,legacy_imported,created_at,started_at,finished_at
                FROM execution_batches WHERE project_id=? {where}
                ORDER BY created_at DESC,id DESC LIMIT ?""", (*args, limit+1)).fetchall()
        items = [dict(r) for r in rows[:limit]]
        next_cursor = cursor_encode([project_id,items[-1]['created_at'].isoformat(),str(items[-1]['id'])]) if len(rows)>limit else None
        return {'items': items, 'cursor': next_cursor}

    def recover_uncertain(self, *, resume_search=False):
        """Only at exclusive engine startup. Pending attempts remain eligible.

        Known search operations may be resumed by the exclusive dispatcher.
        """
        with self.connection(True) as db:
            self._lock(db)
            affected = set()
            for table in _TABLES.values():
                states = "('sent')" if resume_search else "('sent','waiting')"
                rows = db.execute(f"""UPDATE {table} r SET status='interrupted',
                    error='Результат запроса неизвестен после перезапуска',
                    finished_at=GREATEST(clock_timestamp(),r.created_at,r.started_at)
                    FROM prompt_executions e WHERE r.execution_id=e.id AND r.status IN {states}
                    AND e.status='running' AND NOT e.legacy_imported AND NOT r.legacy_imported
                    RETURNING r.execution_id""").fetchall()
                affected.update(r[0] for r in rows)
            rows = db.execute("""UPDATE prompt_model_results r SET sentiment_status='interrupted',
                sentiment_error='Результат оценки неизвестен после перезапуска'
                FROM prompt_executions e WHERE r.execution_id=e.id AND r.sentiment_status='sent'
                AND e.status='running' AND NOT e.legacy_imported AND NOT r.legacy_imported
                RETURNING r.execution_id""").fetchall()
            affected.update(r[0] for r in rows)
            for execution_id in affected:
                self._refresh(db, execution_id)
            return len(affected)

    def require_legacy_drained(self):
        # Called only while owning the shared measurement engine session lock.
        with self.connection() as db:
            if db.execute("SELECT 1 FROM project_measurements WHERE status IN ('queued','running') LIMIT 1").fetchone():
                raise RunConflict('Сначала завершите или отмените старые замеры')
            if db.execute("""SELECT 1 FROM project_measurements m
                LEFT JOIN execution_batches b ON b.legacy_measurement_id=m.id
                WHERE b.id IS NULL LIMIT 1""").fetchone():
                raise RunConflict('Сначала перенесите новые исторические замеры')
            if db.execute("""SELECT 1 FROM execution_batches b
                LEFT JOIN project_measurements m ON m.id=b.legacy_measurement_id
                WHERE b.legacy_imported AND m.id IS NULL LIMIT 1""").fetchone():
                raise RunConflict('Исходный замер перенесённой истории удалён; выполните сверку перед переключением')

    @staticmethod
    def _summary(row):
        # Explicit columns only; never expose a raw configuration snapshot.
        return dict(row)

    def list_page(self, project_id, prompt_id, cursor=None, limit=20):
        if not 1 <= limit <= 100:
            raise ValidationError('Некорректный размер страницы')
        args = [project_id]
        scope = prompt_id or ""
        prompt_filter = ""
        if prompt_id is not None:
            prompt_filter = "AND e.prompt_id=CAST(? AS UUID)"
            args.append(prompt_id)
        where = ''
        if cursor:
            try:
                value = cursor_decode(cursor)
                if not isinstance(value, list) or len(value) != 4 or not all(isinstance(v, str) for v in value):
                    raise ValueError
                scope_project, scope_prompt, timestamp, identity = value
                if (scope_project, scope_prompt) != (project_id, scope):
                    raise ValueError
                time = datetime.fromisoformat(timestamp)
                if time.tzinfo is None:
                    raise ValueError
                args.extend((time, str(UUID(identity))))
            except (ValueError, TypeError, AttributeError) as exc:
                raise ValidationError('Некорректная страница истории') from exc
            where = 'AND (e.created_at,e.id)<(?,CAST(? AS UUID))'
        with self.connection() as db:
            if prompt_id is None:
                if not db.execute('SELECT 1 FROM projects WHERE id=?', (project_id,)).fetchone():
                    raise RunNotFound('Проект не найден')
            elif not db.execute('SELECT 1 FROM project_prompts WHERE project_id=? AND id=CAST(? AS UUID)',
                                (project_id, prompt_id)).fetchone():
                raise RunNotFound('Промпт не найден')
            rows = db.execute(f"""SELECT e.id,e.project_id,e.prompt_id,e.prompt_revision,e.batch_id,
                e.trigger_type,e.status,e.legacy_imported,e.created_at,e.started_at,e.finished_at,
                v.text,v.category,v.group_name
                FROM prompt_executions e JOIN prompt_revisions v
                    ON v.prompt_id=e.prompt_id AND v.revision=e.prompt_revision
                WHERE e.project_id=? {prompt_filter} {where}
                ORDER BY e.created_at DESC,e.id DESC LIMIT ?""", (*args, limit+1)).fetchall()
        items = [self._summary(row) for row in rows[:limit]]
        next_cursor = cursor_encode([project_id,scope,items[-1]['created_at'].isoformat(),str(items[-1]['id'])]) if len(rows)>limit else None
        return {'items': items, 'cursor': next_cursor}

    def get(self, execution_id):
        with self.connection() as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            row = db.execute("""SELECT e.id,e.project_id,e.prompt_id,e.prompt_revision,e.batch_id,
                e.trigger_type,e.status,e.legacy_imported,e.created_at,e.started_at,e.finished_at,
                v.text,v.category,v.group_name
                FROM prompt_executions e JOIN prompt_revisions v
                    ON v.prompt_id=e.prompt_id AND v.revision=e.prompt_revision
                WHERE e.id=CAST(? AS UUID)""", (execution_id,)).fetchone()
            if row is None:
                raise RunNotFound('Выполнение не найдено')
            models = db.execute("""SELECT id,connection_id,provider,model,attempt,status,evidence,
                brand_mentioned,domain_mentioned,sentiment_status,sentiment,error,sentiment_error,
                legacy_imported,created_at,started_at,finished_at FROM prompt_model_results
                WHERE execution_id=CAST(? AS UUID) ORDER BY connection_id,attempt,id""", (execution_id,)).fetchall()
            searches = db.execute("""SELECT id,search_key,provider,attempt,status,documents,error,
                legacy_imported,created_at,started_at,finished_at FROM prompt_search_results
                WHERE execution_id=CAST(? AS UUID) ORDER BY search_key,attempt,id""", (execution_id,)).fetchall()
            cost, attempts = self._costs(db, execution_id)
        return self._summary(row) | {'cost': cost,
            'model_results': [dict(r) | {'cost': attempts.get(('model', str(r['id'])))} for r in models],
            'search_results': [dict(r) | {'cost': attempts.get(('search', str(r['id'])))} for r in searches]}
