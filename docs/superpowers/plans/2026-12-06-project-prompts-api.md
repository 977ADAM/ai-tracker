# Project Prompts API Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Добавить полное управление промптами проекта через `/api/v1/projects/{id}/prompts` без изменения схемы PostgreSQL и остальных настроек проекта.

**Architecture:** Общая доменная функция валидирует весь изменённый список. `ProjectService` выполняет операции над упорядоченным списком, а `ProjectRepository` атомарно проверяет ревизию и заменяет строки `project_prompts` в одной транзакции.

**Tech Stack:** Python 3.13, FastAPI, Pydantic, psycopg 3, PostgreSQL 18, pytest, Ruff.

## Global Constraints

- Не более 20 промптов; текст после trim содержит 1–400 символов и не более 40 слов.
- Тексты уникальны по существующему `normalize_text`.
- `category`: `commercial`, `informational`, `comparative`, `recommendation` или `null`.
- `group`: не более 100 символов после trim; пустая строка становится `null`.
- `position` — целое число от 0; изменения требуют `expected_revision >= 1`.
- Новых миграций, зависимостей, изменений frontend/BFF, перемещения промптов и UUID не добавлять.
- Снимки существующих замеров не изменять.

---

### Task 1: Общая доменная валидация промптов

**Files:**
- Modify: `backend/app/domain/projects.py:110-134`
- Test: `backend/tests/test_project_prompts_api.py`

**Interfaces:**
- Consumes: существующие `_text`, `normalize_text`, `QUERY_CATEGORIES`, `ProjectQuery`, `ValidationError`.
- Produces: `normalize_queries(payload: object) -> list[ProjectQuery]`, используемую `normalize_project` и новым `ProjectService`.

- [ ] **Step 1: Написать падающий тест**

Создать `backend/tests/test_project_prompts_api.py`:

```python
"""Project prompt validation and HTTP API."""

from app.domain.projects import normalize_queries


def test_normalize_queries_trims_prompt_fields():
    assert normalize_queries([
        {"text": "  Где купить?  ", "category": "commercial", "group": "  Розница  "},
        {"text": "Альтернатива", "category": None, "group": "   "},
    ]) == [
        {"text": "Где купить?", "category": "commercial", "group": "Розница"},
        {"text": "Альтернатива", "category": None, "group": None},
    ]
```

- [ ] **Step 2: Запустить тест и подтвердить RED**

Run: `cd backend && uv run pytest tests/test_project_prompts_api.py -q`

Expected: FAIL, потому что `normalize_queries` ещё не существует.

- [ ] **Step 3: Выделить существующую валидацию без изменения правил**

В `backend/app/domain/projects.py` добавить перед `normalize_project`:

```python
def normalize_queries(payload: object) -> list[ProjectQuery]:
    if not isinstance(payload, list) or not 0 <= len(payload) <= 20:
        raise ValidationError("Добавьте не более 20 запросов")
    normalized: list[ProjectQuery] = []
    seen = set()
    for query in payload:
        if not isinstance(query, dict) or set(query) - {"text", "category", "group"}:
            raise ValidationError("Некорректный запрос")
        text = _text(query.get("text"), "Запрос", 400)
        category = query.get("category")
        if len(text.split()) > 40 or normalize_text(text) in seen:
            raise ValidationError(
                "Запросы должны различаться и содержать не более 40 слов"
            )
        if category is not None and category not in QUERY_CATEGORIES:
            raise ValidationError("Неизвестная категория запроса")
        group = query.get("group")
        if group is not None:
            if not isinstance(group, str) or len(group.strip()) > 100:
                raise ValidationError(
                    "Название группы должно содержать не более 100 символов"
                )
            group = group.strip() or None
        seen.add(normalize_text(text))
        normalized.append({"text": text, "category": category, "group": group})
    return normalized
```

В `normalize_project` заменить текущие строки 110–134 (`queries = ...` через `normalized.append(...)`) на:

```python
    normalized = normalize_queries(payload.get("queries", []))
```

- [ ] **Step 4: Проверить новый тест и существующую нормализацию**

Run: `cd backend && uv run pytest tests/test_project_prompts_api.py tests/test_project_setup.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/domain/projects.py backend/tests/test_project_prompts_api.py
git commit -m "refactor: share project prompt validation"
```

---

### Task 2: Чтение промптов через API

**Files:**
- Modify: `backend/app/domain/project_types.py`
- Modify: `backend/app/db/projects.py`
- Modify: `backend/app/service/projects.py`
- Modify: `backend/app/api/schemas/projects.py`
- Modify: `backend/app/api/routers/projects.py`
- Test: `backend/tests/test_project_prompts_api.py`

**Interfaces:**
- Consumes: `normalize_queries` из Task 1 не требуется для чтения; используются существующие `ProjectRepository.connection`, `RunNotFound` и `ContainerDep`.
- Produces:
  - `ProjectRepository.list_prompts(id: str) -> ProjectPromptPage`;
  - `ProjectService.list_prompts(id: str) -> ProjectPromptPage`;
  - `ProjectService.get_prompt(id: str, position: int) -> ProjectPromptResult`;
  - `ProjectPromptPage {items: list[ProjectPrompt], revision: int}`;
  - `ProjectPromptResult {item: ProjectPrompt, revision: int}`.

- [ ] **Step 1: Добавить падающие API-тесты чтения**

Добавить в `backend/tests/test_project_prompts_api.py`:

```python
def _create_project(client, queries):
    response = client.post("/api/v1/projects", json={
        "brand": "Ромашка",
        "site_url": "https://example.com",
        "queries": queries,
    })
    assert response.status_code == 201
    return response.json()


def test_prompt_read_endpoints_return_ordered_items_and_revision(client):
    project = _create_project(client, [
        {"text": "Первый", "category": "informational", "group": "Общие"},
        {"text": "Второй", "category": None, "group": None},
    ])

    response = client.get(f"/api/v1/projects/{project['id']}/prompts")

    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {"position": 0, "text": "Первый", "category": "informational", "group": "Общие"},
            {"position": 1, "text": "Второй", "category": None, "group": None},
        ],
        "revision": 1,
    }
    single = client.get(f"/api/v1/projects/{project['id']}/prompts/1")
    assert single.status_code == 200
    assert single.json() == {
        "item": {"position": 1, "text": "Второй", "category": None, "group": None},
        "revision": 1,
    }


def test_prompt_read_endpoints_reject_unknown_ids_and_invalid_positions(client):
    project = _create_project(client, [{"text": "Первый"}])
    collection = f"/api/v1/projects/{project['id']}/prompts"

    assert client.get("/api/v1/projects/missing/prompts").status_code == 404
    assert client.get(collection + "/9").status_code == 404
    assert client.get(collection + "/-1").status_code == 422
```

- [ ] **Step 2: Подтвердить RED**

Run: `cd backend && uv run pytest tests/test_project_prompts_api.py -q`

Expected: тест нормализации PASS, оба read-теста FAIL с `404` вместо `200`.

- [ ] **Step 3: Добавить внутренние типы**

В `backend/app/domain/project_types.py` после `ProjectQuery` добавить:

```python
class ProjectPrompt(ProjectQuery):
    position: int


class ProjectPromptPage(TypedDict):
    items: list[ProjectPrompt]
    revision: int


class ProjectPromptResult(TypedDict):
    item: ProjectPrompt
    revision: int
```

- [ ] **Step 4: Реализовать чтение в репозитории**

В `backend/app/db/projects.py` импортировать `ProjectPromptPage` и добавить в `ProjectRepository`:

```python
    def list_prompts(self, id: str) -> ProjectPromptPage:
        with self.connection() as db:
            project = db.execute(
                "SELECT revision FROM projects WHERE id=?", (id,)
            ).fetchone()
            if project is None:
                raise RunNotFound("Проект не найден")
            rows = db.execute(
                """SELECT position, text, category, group_name AS "group"
                   FROM project_prompts WHERE project_id=? ORDER BY position""",
                (id,),
            ).fetchall()
        return {
            "items": [
                {
                    "position": row["position"],
                    "text": row["text"],
                    "category": row["category"],
                    "group": row["group"],
                }
                for row in rows
            ],
            "revision": project["revision"],
        }
```

- [ ] **Step 5: Реализовать чтение в сервисе**

В `backend/app/service/projects.py` добавить `RunNotFound` к импорту из `app.core.errors`, импортировать `ProjectPrompt`, `ProjectPromptPage`, `ProjectPromptResult` и добавить:

```python
    @staticmethod
    def _prompt_at(items: list[ProjectPrompt], position: int) -> ProjectPrompt:
        if position < 0 or position >= len(items):
            raise RunNotFound("Промпт не найден")
        return items[position]

    def list_prompts(self, id: str) -> ProjectPromptPage:
        return self.repository.list_prompts(id)

    def get_prompt(self, id: str, position: int) -> ProjectPromptResult:
        page = self.repository.list_prompts(id)
        return {"item": self._prompt_at(page["items"], position), "revision": page["revision"]}
```

- [ ] **Step 6: Добавить схемы и роуты**

В `backend/app/api/schemas/projects.py` после `ProjectQuerySchema` добавить:

```python
class ProjectPromptSchema(ProjectQuerySchema):
    position: int = Field(ge=0)


class ProjectPromptListResponse(BaseModel):
    items: list[ProjectPromptSchema]
    revision: int


class ProjectPromptResponse(BaseModel):
    item: ProjectPromptSchema
    revision: int
```

В `backend/app/api/routers/projects.py` добавить `Path` к импорту FastAPI, импортировать `ProjectPromptListResponse`, `ProjectPromptResponse` и добавить:

```python
@router.get("/{id}/prompts", response_model=ProjectPromptListResponse)
def list_project_prompts(id: str, container: ContainerDep):
    return container.projects.list_prompts(id)


@router.get("/{id}/prompts/{position}", response_model=ProjectPromptResponse)
def get_project_prompt(
    id: str,
    container: ContainerDep,
    position: int = Path(ge=0),
):
    return container.projects.get_prompt(id, position)
```

- [ ] **Step 7: Проверить GREEN**

Run: `cd backend && uv run pytest tests/test_project_prompts_api.py tests/test_project_prompts_migration.py -q`

Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add backend/app/domain/project_types.py backend/app/db/projects.py backend/app/service/projects.py backend/app/api/schemas/projects.py backend/app/api/routers/projects.py backend/tests/test_project_prompts_api.py
git commit -m "feat: add project prompt read API"
```

---

### Task 3: Добавление, изменение и удаление промптов

**Files:**
- Modify: `backend/app/domain/project_types.py`
- Modify: `backend/app/db/projects.py`
- Modify: `backend/app/service/projects.py`
- Modify: `backend/app/api/schemas/projects.py`
- Modify: `backend/app/api/routers/projects.py`
- Modify: `backend/README.md:315-330`
- Test: `backend/tests/test_project_prompts_api.py`

**Interfaces:**
- Consumes: `normalize_queries` из Task 1 и read-методы/типы из Task 2.
- Produces:
  - `ProjectRepository.replace_prompts(id: str, prompts: list[ProjectQuery], expected_revision: int) -> ProjectPromptPage`;
  - `ProjectService.create_prompt(id: str, query: ProjectQuery, expected_revision: int) -> ProjectPromptResult`;
  - `ProjectService.update_prompt(id: str, position: int, query: ProjectQuery, expected_revision: int) -> ProjectPromptResult`;
  - `ProjectService.delete_prompt(id: str, position: int, expected_revision: int) -> ProjectPromptRevision`.

- [ ] **Step 1: Написать падающий сценарий полного управления**

Добавить в `backend/tests/test_project_prompts_api.py`:

```python
def test_prompt_mutations_increment_revision_and_preserve_order(client):
    project = _create_project(client, [{"text": "Первый", "category": "informational"}])
    collection = f"/api/v1/projects/{project['id']}/prompts"

    created = client.post(collection, json={
        "text": "Второй", "category": "commercial", "group": "Розница", "expected_revision": 1,
    })
    assert created.status_code == 201
    assert created.json() == {
        "item": {"position": 1, "text": "Второй", "category": "commercial", "group": "Розница"},
        "revision": 2,
    }

    updated = client.put(collection + "/0", json={
        "text": "Обновлённый", "category": "comparative", "group": None, "expected_revision": 2,
    })
    assert updated.status_code == 200
    assert updated.json() == {
        "item": {"position": 0, "text": "Обновлённый", "category": "comparative", "group": None},
        "revision": 3,
    }
    assert client.get(f"/api/v1/projects/{project['id']}").json()["queries"] == [
        {"text": "Обновлённый", "category": "comparative", "group": None},
        {"text": "Второй", "category": "commercial", "group": "Розница"},
    ]

    deleted = client.delete(collection + "/0?expected_revision=3")
    assert deleted.status_code == 200
    assert deleted.json() == {"revision": 4}
    assert client.get(collection).json() == {
        "items": [
            {"position": 0, "text": "Второй", "category": "commercial", "group": "Розница"},
        ],
        "revision": 4,
    }
```

- [ ] **Step 2: Добавить падающие проверки ревизий**

Добавить:

```python
def test_prompt_mutations_require_current_revision(client):
    project = _create_project(client, [{"text": "Первый"}])
    collection = f"/api/v1/projects/{project['id']}/prompts"

    assert client.post(collection, json={"text": "Второй", "expected_revision": 2}).status_code == 409
    assert client.put(collection + "/0", json={"text": "Другой", "expected_revision": 2}).status_code == 409
    assert client.delete(collection + "/0?expected_revision=2").status_code == 409
    assert client.get(collection).json()["revision"] == 1

    assert client.post(collection, json={"text": "Второй"}).status_code == 422
    assert client.put(collection + "/0", json={"text": "Другой"}).status_code == 422
    assert client.delete(collection + "/0").status_code == 422
```

- [ ] **Step 3: Добавить падающие проверки валидации**

Добавить:

```python
def test_prompt_mutations_validate_the_resulting_list(client):
    project = _create_project(client, [{"text": "Первый"}])
    collection = f"/api/v1/projects/{project['id']}/prompts"

    duplicate = client.post(collection, json={"text": " Первый ", "expected_revision": 1})
    assert duplicate.status_code == 400
    category = client.post(collection, json={
        "text": "Второй", "category": "unknown", "expected_revision": 1,
    })
    assert category.status_code == 400
    assert client.put(collection + "/9", json={
        "text": "Другой", "expected_revision": 1,
    }).status_code == 404
    assert client.post(collection, json={
        "text": "Второй", "expected_revision": 1, "position": 9,
    }).status_code == 422


def test_prompt_creation_enforces_the_twenty_prompt_limit(client):
    project = _create_project(client, [{"text": f"Запрос {index}"} for index in range(20)])
    response = client.post(f"/api/v1/projects/{project['id']}/prompts", json={
        "text": "Лишний", "expected_revision": 1,
    })
    assert response.status_code == 400
```

- [ ] **Step 4: Подтвердить RED для всех новых сценариев**

Run: `cd backend && uv run pytest tests/test_project_prompts_api.py -q`

Expected: read-тесты PASS; mutation-тесты FAIL, потому что POST/PUT/DELETE возвращают `404` или `405`.

- [ ] **Step 5: Добавить тип результата удаления**

В `backend/app/domain/project_types.py` после `ProjectPromptResult` добавить:

```python
class ProjectPromptRevision(TypedDict):
    revision: int
```

- [ ] **Step 6: Реализовать атомарную замену промптов**

В `backend/app/db/projects.py` добавить `ProjectQuery` к текущему импорту типов и метод:

```python
    def replace_prompts(
        self,
        id: str,
        prompts: list[ProjectQuery],
        expected_revision: int,
    ) -> ProjectPromptPage:
        with self.connection(True) as db:
            row = db.execute(
                """UPDATE projects SET revision=revision+1, updated_at=?
                   WHERE id=? AND revision=? RETURNING revision""",
                (stamp(), id, expected_revision),
            ).fetchone()
            if row is None:
                if db.execute("SELECT 1 FROM projects WHERE id=?", (id,)).fetchone():
                    raise ProjectRevisionConflict(
                        "Проект уже изменён. Сохраните свои правки отдельно и обновите страницу"
                    )
                raise RunNotFound("Проект не найден")
            db.execute("DELETE FROM project_prompts WHERE project_id=?", (id,))
            self._insert_prompts(db, id, prompts)
        return {
            "items": [
                {"position": position, **prompt}
                for position, prompt in enumerate(prompts)
            ],
            "revision": row["revision"],
        }
```

- [ ] **Step 7: Реализовать операции в сервисе**

В `backend/app/service/projects.py` импортировать `normalize_queries`, `ProjectQuery`, `ProjectPromptRevision` и добавить:

```python
    @staticmethod
    def _prompt_queries(items: list[ProjectPrompt]) -> list[ProjectQuery]:
        return [
            {"text": item["text"], "category": item.get("category"), "group": item.get("group")}
            for item in items
        ]

    def create_prompt(
        self, id: str, query: ProjectQuery, expected_revision: int
    ) -> ProjectPromptResult:
        current = self.repository.list_prompts(id)
        prompts = self._prompt_queries(current["items"])
        prompts.append(query)
        normalized = normalize_queries(prompts)
        page = self.repository.replace_prompts(id, normalized, expected_revision)
        return {"item": page["items"][-1], "revision": page["revision"]}

    def update_prompt(
        self, id: str, position: int, query: ProjectQuery, expected_revision: int
    ) -> ProjectPromptResult:
        current = self.repository.list_prompts(id)
        self._prompt_at(current["items"], position)
        prompts = self._prompt_queries(current["items"])
        prompts[position] = query
        normalized = normalize_queries(prompts)
        page = self.repository.replace_prompts(id, normalized, expected_revision)
        return {"item": page["items"][position], "revision": page["revision"]}

    def delete_prompt(
        self, id: str, position: int, expected_revision: int
    ) -> ProjectPromptRevision:
        current = self.repository.list_prompts(id)
        self._prompt_at(current["items"], position)
        prompts = self._prompt_queries(current["items"])
        prompts.pop(position)
        normalized = normalize_queries(prompts)
        page = self.repository.replace_prompts(id, normalized, expected_revision)
        return {"revision": page["revision"]}
```

- [ ] **Step 8: Добавить схемы записи**

В `backend/app/api/schemas/projects.py` импортировать `ProjectQuery` из `app.domain.project_types` и добавить:

```python
class ProjectPromptWriteRequest(ProjectQuerySchema):
    expected_revision: int = Field(strict=True, ge=1)

    def to_query(self) -> ProjectQuery:
        return {"text": self.text, "category": self.category, "group": self.group}


class ProjectPromptRevisionResponse(BaseModel):
    revision: int
```

- [ ] **Step 9: Добавить изменяющие роуты**

В `backend/app/api/routers/projects.py` импортировать `ProjectPromptRevisionResponse`, `ProjectPromptWriteRequest` и добавить:

```python
@router.post("/{id}/prompts", status_code=201, response_model=ProjectPromptResponse)
def create_project_prompt(id: str, payload: ProjectPromptWriteRequest, container: ContainerDep):
    return container.projects.create_prompt(id, payload.to_query(), payload.expected_revision)


@router.put("/{id}/prompts/{position}", response_model=ProjectPromptResponse)
def update_project_prompt(
    id: str,
    payload: ProjectPromptWriteRequest,
    container: ContainerDep,
    position: int = Path(ge=0),
):
    return container.projects.update_prompt(id, position, payload.to_query(), payload.expected_revision)


@router.delete("/{id}/prompts/{position}", response_model=ProjectPromptRevisionResponse)
def delete_project_prompt(
    id: str,
    container: ContainerDep,
    position: int = Path(ge=0),
    expected_revision: int = Query(ge=1),
):
    return container.projects.delete_prompt(id, position, expected_revision)
```

- [ ] **Step 10: Проверить все сценарии API**

Run: `cd backend && uv run pytest tests/test_project_prompts_api.py tests/test_project_prompts_migration.py tests/test_project_setup.py -q`

Expected: PASS.

- [ ] **Step 11: Обновить backend-документацию**

В таблицу проектов в `backend/README.md` после строки генерации добавить:

```markdown
| `GET` | `/api/v1/projects/{id}/prompts` | Упорядоченные промпты и текущая ревизия проекта |
| `GET` | `/api/v1/projects/{id}/prompts/{position}` | Один промпт и текущая ревизия |
| `POST` | `/api/v1/projects/{id}/prompts` | Добавить промпт в конец; обязателен `expected_revision` |
| `PUT` | `/api/v1/projects/{id}/prompts/{position}` | Заменить поля промпта; обязателен `expected_revision` |
| `DELETE` | `/api/v1/projects/{id}/prompts/{position}?expected_revision=N` | Удалить промпт и сдвинуть последующие позиции |
```

- [ ] **Step 12: Запустить полные backend-проверки**

Run: `cd backend && uv run --frozen ruff check .`

Expected: `All checks passed!`.

Run: `cd backend && uv run --frozen pytest`

Expected: все тесты PASS; существующие пропуски допустимы только с прежними причинами.

- [ ] **Step 13: Commit**

```bash
git add backend/app/domain/project_types.py backend/app/db/projects.py backend/app/service/projects.py backend/app/api/schemas/projects.py backend/app/api/routers/projects.py backend/tests/test_project_prompts_api.py backend/README.md docs/superpowers/specs/2026-12-06-project-prompts-api-design.md docs/superpowers/plans/2026-12-06-project-prompts-api.md
git commit -m "feat: manage project prompts"
```
