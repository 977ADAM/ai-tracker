"""Match active prompts without guessing identity from their position."""

from uuid import UUID

from app.core.errors import ValidationError
from app.domain.project_types import ProjectQuery


def prompt_id(value: object) -> str:
    if not isinstance(value, str):
        raise ValidationError("Некорректный ID промпта")
    try:
        return str(UUID(value))
    except ValueError as exc:
        raise ValidationError("Некорректный ID промпта") from exc


def match_prompts(
    incoming: list[ProjectQuery], active: list[ProjectQuery]
) -> list[ProjectQuery | None]:
    """Explicit IDs win; legacy callers may match an exact, unique active text.

    Never match an archived prompt or infer identity from array position.
    """
    by_id = {q["id"]: q for q in active}
    claimed: set[str] = set()
    for q in incoming:
        if q.get("id") is not None:
            id = prompt_id(q["id"])
            if id not in by_id or id in claimed:
                raise ValidationError("Промпт не принадлежит активному списку проекта или повторяется")
            claimed.add(id)
    result = []
    for q in incoming:
        if q.get("id") is not None:
            result.append(by_id[prompt_id(q["id"])])
            continue
        matches = [p for p in active if p["id"] not in claimed and p["text"] == q["text"]]
        previous = matches[0] if len(matches) == 1 else None
        if previous is not None:
            claimed.add(previous["id"])
        result.append(previous)
    return result
