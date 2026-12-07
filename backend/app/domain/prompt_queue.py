"""State reduction for a prompt execution (or a batch of executions)."""


def parent_status(states: list[str], *, started: bool) -> str:
    if not states:
        raise ValueError("An execution must contain at least one task")
    if not set(states) <= {"pending", "sent", "waiting", "queued", "running", "success", "error", "completed", "failed", "cancelled", "interrupted"}:
        raise ValueError("Unknown task state")
    if any(s in {"pending", "sent", "waiting", "queued", "running"} for s in states):
        return "running" if started else "queued"
    if "interrupted" in states:
        return "interrupted"
    if all(s == "cancelled" for s in states):
        return "cancelled"
    if any(s in {"success", "completed"} for s in states):
        return "completed"  # partial success; retain each individual failure
    return "failed"
