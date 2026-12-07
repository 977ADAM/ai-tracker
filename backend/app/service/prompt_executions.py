"""Prepare one prompt execution using the existing validated snapshot builder.

The HTTP layer controls admission according to the active runtime.
"""

from app.core.errors import RunConflict, RunNotFound, ValidationError
from app.service.async_database import run_db


class PromptExecutionService:
    def __init__(self, repository, projects, prepare_snapshot):
        self.repository = repository
        self.projects = projects
        self.prepare_snapshot = prepare_snapshot

    async def enqueue(self, project_id, prompt_id, connection_ids=None, *, include_search=True):
        project = await run_db(self.projects.get, project_id)
        prompt = next((p for p in project['queries'] if p.get('id') == prompt_id), None)
        if prompt is None:
            raise RunNotFound('Активный промпт не найден')
        available = project['connection_ids']
        chosen = list(available if connection_ids is None else connection_ids)
        if not chosen or len(set(chosen)) != len(chosen) or not set(chosen) <= set(available):
            raise ValidationError('Выберите подключения моделей проекта')
        selected = dict(project, queries=[prompt], connection_ids=chosen,
                        yandex_enabled=bool(project['yandex_enabled'] and include_search))
        snapshot, estimate = await run_db(self.prepare_snapshot, selected)
        execution_id = await run_db(self.repository.enqueue, project_id, project['revision'], prompt_id, snapshot)
        return {'id': execution_id, 'estimate': estimate}

    async def enqueue_batch(self, project_id, prompt_ids=None, groups=None,
                            connection_ids=None, *, include_search=True):
        project = await run_db(self.projects.get, project_id)
        if prompt_ids is not None and groups is not None:
            raise ValidationError('Выберите промпты или группы, но не оба фильтра')
        queries = project['queries']
        if prompt_ids is not None:
            selected_ids = set(prompt_ids)
            if not selected_ids or len(selected_ids) != len(prompt_ids):
                raise ValidationError('Некорректный список промптов')
            queries = [q for q in queries if q.get('id') in selected_ids]
            if len(queries) != len(selected_ids):
                raise RunNotFound('Активный промпт не найден')
        if groups is not None:
            selected_groups = set(groups)
            if not selected_groups or len(selected_groups) != len(groups):
                raise ValidationError('Некорректный список групп')
            queries = [q for q in queries if q.get('group') in selected_groups]
            if {q.get('group') for q in queries} != selected_groups:
                raise ValidationError('Группа не найдена в активных промптах')
        if not queries:
            raise ValidationError('Нет активных промптов для запуска')
        available = project['connection_ids']
        chosen = list(available if connection_ids is None else connection_ids)
        if not chosen or len(set(chosen)) != len(chosen) or not set(chosen) <= set(available):
            raise ValidationError('Выберите подключения моделей проекта')
        selected = dict(project, queries=queries, connection_ids=chosen,
                        yandex_enabled=bool(project['yandex_enabled'] and include_search))
        snapshot, estimate = await run_db(self.prepare_snapshot, selected)
        batch_id = await run_db(self.repository.enqueue_batch, project_id, project['revision'], snapshot)
        return {'id': batch_id, 'estimate': estimate, 'prompt_count': len(queries)}

    def cancel_batch(self, batch_id):
        if not self.repository.cancel_batch(batch_id):
            self.repository.get_batch(batch_id)
            raise RunConflict('Групповой запуск нельзя отменить')
        return self.repository.get_batch(batch_id)

    async def rerun(self, execution_id):
        """Explicit new execution with current settings; never replay a sent attempt."""
        previous = await run_db(self.repository.get, execution_id)
        if previous['status'] in ('queued', 'running'):
            raise RunConflict('Сначала завершите или отмените выполнение')
        connections = list(dict.fromkeys(r['connection_id'] for r in previous['model_results']))
        return await self.enqueue(previous['project_id'], str(previous['prompt_id']), connections,
                                  include_search=bool(previous['search_results']))

    def cancel(self, execution_id):
        if not self.repository.cancel(execution_id):
            self.repository.get(execution_id)  # distinguish 404 from an invalid transition
            raise RunConflict('Выполнение нельзя отменить')
        return self.repository.get(execution_id)
