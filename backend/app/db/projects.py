"""Project CRUD; snapshots belong to measurements, not mutable projects."""

import json
from typing import cast
from uuid import uuid4

from app.core.database import Row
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
from app.domain.project_types import Page, ProjectRecord, ProjectSettings


class ProjectRepository(ProjectStorage):
    @staticmethod
    def public(row: Row) -> ProjectRecord:
        # JSON is a storage boundary; keep legacy defaults and existing fields.
        return cast(
            ProjectRecord,
            {
                "include_subdomains": True,
                "brand_description": "",
                "brand_aliases": [],
                "yandex_depth": 10,
                **json.loads(row["input_json"]),
                "id": row["id"],
                "revision": row["revision"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            },
        )

    def create(self, input: ProjectSettings) -> ProjectRecord:
        id, now = str(uuid4()), stamp()
        with self.connection(True) as db:
            db.execute(
                "INSERT INTO projects(id,input_json,created_at,updated_at) VALUES(?,?,?,?)",
                (id, encode(input), now, now),
            )
        return self.get(id)

    def get(self, id: str) -> ProjectRecord:
        with self.connection() as db:
            row = db.execute("SELECT * FROM projects WHERE id=?", (id,)).fetchone()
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
        sql = "UPDATE projects SET input_json=?,revision=revision+1,updated_at=? WHERE id=?"
        args: tuple[str | int, ...] = (encode(input), stamp(), id)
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
            return self.public(row)

    def list_page(self, cursor: str | None = None, limit: int = 20) -> Page[ProjectRecord]:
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
                f"SELECT * FROM projects {where} ORDER BY created_at DESC,id DESC LIMIT ?",
                (*args, limit + 1),
            ).fetchall()
        items = [self.public(r) for r in rows[:limit]]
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
            if not db.execute("DELETE FROM projects WHERE id=?", (id,)).rowcount:
                raise RunNotFound("Проект не найден")
