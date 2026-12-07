"""Project CRUD; snapshots belong to measurements, not mutable projects."""

from typing import cast
from uuid import uuid4

from app.core.database import Connection
from app.core.errors import (
    ProjectRevisionConflict,
    RunConflict,
    RunNotFound,
    ValidationError,
)
from app.db.project_storage import (
    ProjectStorage,
    cursor_decode,
    cursor_encode,
    encode,
    stamp,
)
from app.domain.project_types import (
    Page,
    ProjectListRecord,
    ProjectQuery,
    ProjectRecord,
    ProjectSettings,
)
from app.domain.prompt_identity import match_prompts
from app.domain.search import TOP_RESULTS


def _settings_values(settings: ProjectSettings) -> tuple:
    return (
        settings.get("name", settings.get("brand", "")),
        settings.get("brand", ""),
        settings.get("site_url", ""),
        settings.get("include_subdomains", True),
        settings.get("brand_description", ""),
        settings.get("brand_aliases", []),
        settings.get("connection_ids", []),
        encode(settings.get("competitors", [])),
        encode({"yandex": {
            "enabled": settings.get("yandex_enabled", False),
            "region": settings.get("yandex_region", 213),
            "depth": settings.get("yandex_depth", TOP_RESULTS),
        }}),
    )


class ProjectRepository(ProjectStorage):
    @staticmethod
    def public(row: dict) -> ProjectRecord:
        record = dict(row)
        search = record.pop("search_settings").get("yandex", {})
        return cast(
            ProjectRecord,
            {
                **record,
                "yandex_enabled": search.get("enabled", False),
                "yandex_region": search.get("region", 213),
                "yandex_depth": search.get("depth", TOP_RESULTS),
            },
        )

    @staticmethod
    def _sync_prompts(db: Connection, project_id: str, prompts: list[ProjectQuery]) -> list[ProjectQuery]:
        active = db.execute(
            """SELECT id::text AS id, revision, text, category, group_name AS "group"
               FROM project_prompts WHERE project_id=? AND archived_at IS NULL
               ORDER BY position""", (project_id,),
        ).fetchall()
        matches = match_prompts(prompts, active)
        retained = {previous["id"] for previous in matches if previous is not None}
        for previous in active:
            if previous["id"] not in retained:
                db.execute(
                    """UPDATE project_prompts SET archived_at=CURRENT_TIMESTAMP,
                       updated_at=CURRENT_TIMESTAMP, position=NULL WHERE id=CAST(? AS UUID)""",
                    (previous["id"],),
                )
        result = []
        for position, (prompt, previous) in enumerate(zip(prompts, matches, strict=True)):
            content = (prompt["text"], prompt.get("category"), prompt.get("group"))
            if previous is None:
                id, revision = str(uuid4()), 1
                db.execute(
                    """INSERT INTO project_prompts (id, project_id, position, text, category, group_name)
                       VALUES (CAST(? AS UUID), ?, ?, ?, ?, ?)""",
                    (id, project_id, position, *content),
                )
                changed = True
            else:
                id, revision = previous["id"], previous["revision"]
                changed = content != (previous["text"], previous["category"], previous["group"])
                if changed:
                    revision += 1
                db.execute(
                    """UPDATE project_prompts SET position=?, text=?, category=?, group_name=?,
                       revision=?, updated_at=CASE WHEN ? <> 0 OR position IS DISTINCT FROM ?
                           THEN CURRENT_TIMESTAMP ELSE updated_at END WHERE id=CAST(? AS UUID)""",
                    (position, *content, revision, changed, position, id),
                )
            if changed:
                db.execute(
                    """INSERT INTO prompt_revisions (prompt_id, revision, text, category, group_name)
                       VALUES (CAST(? AS UUID), ?, ?, ?, ?)""",
                    (id, revision, *content),
                )
            result.append({"id": id, "revision": revision, "text": content[0],
                           "category": content[1], "group": content[2]})
        return result

    def create(self, input: ProjectSettings) -> ProjectRecord:
        id, now = str(uuid4()), stamp()
        prompts = input.get("queries", [])
        with self.connection(True) as db:
            row = db.execute(
                """INSERT INTO projects (
                    id, created_at, updated_at, name, brand, site_url,
                    include_subdomains, brand_description, brand_aliases, connection_ids,
                    competitors, search_settings
                )
                VALUES (?, ?, ?, ?, ?, ?, ? <> 0, ?, ?, ?,
                        CAST(? AS JSONB), CAST(? AS JSONB))
                RETURNING *""",
                (id, now, now, *_settings_values(input)),
            ).fetchone()
            prompts = self._sync_prompts(db, id, prompts)
            return self.public({**row, "queries": prompts})

    def get(self, id: str) -> ProjectRecord:
        with self.connection() as db:
            row = db.execute(
                """SELECT p.*, COALESCE((
                       SELECT jsonb_agg(
                           jsonb_build_object('id', prompt.id, 'revision', prompt.revision,
                                              'text', prompt.text, 'category', prompt.category, 'group', prompt.group_name)
                           ORDER BY prompt.position
                       )
                       FROM project_prompts prompt WHERE prompt.project_id = p.id AND prompt.archived_at IS NULL
                   ), '[]'::jsonb) AS queries
                   FROM projects p WHERE p.id=?""",
                (id,),
            ).fetchone()
            if row is None:
                raise RunNotFound("Проект не найден")
            return self.public(row)

    def update(
        self,
        id: str,
        input: ProjectSettings,
        expected_revision: int | None = None,
    ) -> ProjectRecord:
        # Compare and update in one statement: PostgreSQL rechecks the revision
        # after waiting for a concurrent writer. RETURNING also avoids a race
        # with a subsequent update between committing and reading our response.
        sql = """UPDATE projects SET name=?, brand=?, site_url=?, include_subdomains=(? <> 0),
                 brand_description=?, brand_aliases=?, connection_ids=?,
                 competitors=CAST(? AS JSONB), search_settings=CAST(? AS JSONB),
                 revision=revision+1, updated_at=? WHERE id=?"""
        args = (*_settings_values(input), stamp(), id)
        if expected_revision is not None:
            sql += " AND revision=?"
            args += (expected_revision,)
        with self.connection(True) as db:
            row = db.execute(sql + " RETURNING *", args).fetchone()
            if row is None:
                if expected_revision is not None and db.execute(
                    "SELECT 1 FROM projects WHERE id=?", (id,)
                ).fetchone():
                    raise ProjectRevisionConflict(
                        "Проект уже изменён. Сохраните свои правки отдельно и обновите страницу"
                    )
                raise RunNotFound("Проект не найден")
            prompts = input.get("queries", [])
            prompts = self._sync_prompts(db, id, prompts)
            return self.public({**row, "queries": prompts})

    def list_page(self, cursor: str | None = None, limit: int = 20) -> Page[ProjectListRecord]:
        if not 1 <= limit <= 100:
            raise ValidationError("Некорректный размер страницы")
        args = []
        where = ""
        if cursor:
            value = cursor_decode(cursor)
            if (
                not isinstance(value, list)
                or len(value) != 2
                or any(not isinstance(x, str) for x in value)
            ):
                raise ValidationError("Некорректная страница проектов")
            where = "WHERE (created_at,id)<(?,?)"
            args.extend(value)
        with self.connection() as db:
            rows = db.execute(
                f"""SELECT id, name, brand, site_url, connection_ids, created_at
                    FROM projects {where} ORDER BY created_at DESC,id DESC LIMIT ?""",
                (*args, limit + 1),
            ).fetchall()
        items = [cast(ProjectListRecord, row) for row in rows[:limit]]
        return {
            "items": items,
            "cursor": cursor_encode([items[-1]["created_at"], items[-1]["id"]])
            if len(rows) > limit
            else None,
        }

    def delete(self, id: str) -> None:
        with self.connection(True) as db:
            # Serialize with measurement creation before checking active work.
            if not db.execute(
                "SELECT 1 FROM projects WHERE id=? FOR UPDATE", (id,)
            ).fetchone():
                raise RunNotFound("Проект не найден")
            if db.execute(
                "SELECT 1 FROM project_measurements WHERE project_id=? AND status IN ('queued','running')",
                (id,),
            ).fetchone():
                raise RunConflict("Сначала завершите или отмените замер")
            if db.execute(
                "SELECT 1 FROM prompt_executions WHERE project_id=? AND status IN ('queued','running')",
                (id,),
            ).fetchone():
                raise RunConflict("Сначала завершите или отмените выполнение промптов")
            if not db.execute("DELETE FROM projects WHERE id=?", (id,)).rowcount:
                raise RunNotFound("Проект не найден")
