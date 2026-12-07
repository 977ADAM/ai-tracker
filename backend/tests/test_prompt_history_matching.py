"""Pure import-policy tests: run without PostgreSQL or application fixtures."""

from importlib import import_module
from uuid import UUID

import pytest

migration = import_module("migrations.versions.0015_import_prompt_history")
A = UUID("00000000-0000-0000-0000-000000000001")
B = UUID("00000000-0000-0000-0000-000000000002")
Q = {"text": "CRM", "group": "sales"}
SIG = ("CRM", None, "sales")


def test_exact_identity_requires_matching_immutable_content():
    revisions = {(A, 1): SIG, (B, 1): SIG}
    candidates = {SIG: [(A, 1), (B, 1)]}
    assert migration._match({**Q, "id": str(A), "revision": 1}, revisions, candidates, True) == ((A, 1), "explicit_revision")
    for query in ({**Q, "id": str(A), "revision": 2}, {**Q, "id": "invalid", "revision": 1},
                  {**Q, "id": str(A), "revision": True}, {**Q, "id": str(A), "revision": 1, "text": "different"}):
        assert migration._match(query, revisions, candidates, False) == (None, "isolated")


def test_no_position_guessing_or_ambiguous_content():
    assert migration._match(Q, {}, {SIG: [(A, 1)]}, False) == ((A, 1), "unique_content")
    assert migration._match(Q, {}, {SIG: [(A, 1)]}, True) == (None, "isolated")
    assert migration._match(Q, {}, {SIG: [(A, 1), (B, 1)]}, False) == (None, "isolated")
    assert migration._match(Q, {}, {}, False) == (None, "isolated")
    assert migration._match({**Q, "group": "other"}, {}, {SIG: [(A, 1)]}, False) == (None, "isolated")


def test_stable_ids_and_known_time_only():
    assert migration._id("execution", "old", 0) == migration._id("execution", "old", 0)
    assert migration._id("execution", "old", 0) != migration._id("execution", "old", 1)
    assert migration._id("batch", "old") != migration._id("execution", "old", 0)
    assert migration._time(None) is None
    assert migration._time("2026-01-01T10:00:00+03:00").utcoffset().total_seconds() == 10800
    with pytest.raises(ValueError):
        migration._time("2026-01-01T10:00:00")


@pytest.mark.parametrize(("statuses", "expected"), [
    (["success", "error"], "completed"), (["error"], "failed"),
    (["cancelled", "cancelled"], "cancelled"), (["interrupted", "error"], "interrupted"),
    ([], "interrupted"),
])
def test_execution_status(statuses, expected):
    assert migration._execution_status(statuses) == expected


def test_copy_verification_detects_missing_or_changed_values():
    expected = [{"id": A, "evidence": {"text": "original"}}]
    migration._verify(expected, expected)
    with pytest.raises(ValueError):
        migration._verify([], expected)
    with pytest.raises(ValueError):
        migration._verify([{"id": A, "evidence": {"text": "modified"}}], expected)
