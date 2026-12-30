# Feature: briefready-2.0, Property 21: Change history diff correctness (integration)

"""
Integration tests for the change history diff logic as exercised through the
app/UI layer call sequence.

These tests do NOT duplicate the unit-level property in test_db_properties.py;
they verify that the same diff invariants hold when the functions are called in
the same order that app.py uses them, and that the returned ChangeHistoryRow
objects are UI-ready (i.e. the JSON arrays are deserialised to Python lists).

Requirements: 14.3
"""

from __future__ import annotations

import os
import tempfile
from datetime import datetime

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from core.db import (
    create_project,
    init_db,
    list_change_history,
    record_change_history,
    save_version,
)
from core.schemas import Analysis, ChangeHistoryRow, Requirement


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _make_analysis(req_specs: list[tuple[str, str, str]]) -> Analysis:
    """
    Build an Analysis from a list of (id, description, status) triples.
    Duplicate IDs are collapsed keeping the first occurrence.
    """
    seen: dict[str, tuple[str, str]] = {}
    for rid, desc, status in req_specs:
        if rid not in seen:
            seen[rid] = (desc, status)
    reqs = [
        Requirement(
            id=rid,
            description=desc,
            category="Functional",
            status=status,  # type: ignore[arg-type]
        )
        for rid, (desc, status) in seen.items()
    ]
    return Analysis(project_overview="integration-test", requirements=reqs)


def _expected_diff(
    prev: Analysis, new: Analysis
) -> tuple[set[str], set[str], set[str]]:
    """Reference diff formula: added / removed / modified."""
    prev_map = {r.id: (r.description, r.status) for r in prev.requirements}
    new_map = {r.id: (r.description, r.status) for r in new.requirements}
    added = set(new_map) - set(prev_map)
    removed = set(prev_map) - set(new_map)
    modified = {
        rid
        for rid in new_map
        if rid in prev_map and new_map[rid] != prev_map[rid]
    }
    return added, removed, modified


# ---------------------------------------------------------------------------
# Test 1 — Full round-trip via the app.py call sequence (temp file DB)
# ---------------------------------------------------------------------------

def test_record_and_list_change_history_integration_round_trip() -> None:
    """
    Verify that the app.py call sequence:
      init_db → create_project → save_version (prev) → save_version (new)
      → record_change_history → list_change_history
    produces a ChangeHistoryRow whose diff fields match the reference formula,
    and that the row retrieved via list_change_history is identical to the
    one returned directly by record_change_history.

    Uses a temporary file DB (not :memory:) to replicate real app usage.
    """
    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        init_db(db_path=db_path)
        project = create_project("integration-round-trip", db_path=db_path)

        prev_analysis = _make_analysis([
            ("R1", "Existing requirement one", "CONFIRMED"),
            ("R2", "Existing requirement two", "UNCLEAR"),
            ("R3", "Will be removed", "CONFIRMED"),
        ])
        new_analysis = _make_analysis([
            ("R1", "Existing requirement one", "CONFIRMED"),          # unchanged
            ("R2", "Existing requirement two – modified", "CONFIRMED"),  # modified
            ("R4", "Brand new requirement", "CONFIRMED"),             # added
        ])

        prev_version = save_version(project.id, prev_analysis, [], db_path=db_path)
        new_version = save_version(project.id, new_analysis, [], db_path=db_path)

        row = record_change_history(
            project.id, new_version, prev_analysis, db_path=db_path
        )

        exp_added, exp_removed, exp_modified = _expected_diff(prev_analysis, new_analysis)

        assert set(row.added) == exp_added, (
            f"added mismatch: got {sorted(row.added)}, expected {sorted(exp_added)}"
        )
        assert set(row.removed) == exp_removed, (
            f"removed mismatch: got {sorted(row.removed)}, expected {sorted(exp_removed)}"
        )
        assert set(row.modified) == exp_modified, (
            f"modified mismatch: got {sorted(row.modified)}, expected {sorted(exp_modified)}"
        )

        # Retrieve via list_change_history (the path the UI uses).
        history = list_change_history(project.id, db_path=db_path)
        assert len(history) == 1, f"Expected 1 history row, got {len(history)}"
        stored = history[0]

        assert set(stored.added) == exp_added
        assert set(stored.removed) == exp_removed
        assert set(stored.modified) == exp_modified
        assert stored.version_number == new_version.version_number
        assert stored.timestamp == row.timestamp
        assert stored.summary == row.summary
        assert stored.version_id == new_version.id
        assert stored.project_id == project.id
    finally:
        try:
            os.unlink(db_path)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Test 2 — UI-layer deserialization: diff fields are Python lists, not strings
# ---------------------------------------------------------------------------

def test_change_history_row_fields_are_python_lists_not_json_strings() -> None:
    """
    After calling list_change_history(), every ChangeHistoryRow.added,
    .modified, and .removed must be a Python list (not a JSON string).
    This confirms the DB layer deserialises the stored JSON arrays before
    returning, as required by Req 14.3.
    """
    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        init_db(db_path=db_path)
        project = create_project("ui-deserialization-test", db_path=db_path)

        prev_analysis = _make_analysis([
            ("R1", "Alpha", "CONFIRMED"),
            ("R2", "Beta", "UNCLEAR"),
        ])
        new_analysis = _make_analysis([
            ("R1", "Alpha updated", "CONFIRMED"),  # modified
            ("R3", "Gamma", "CONFIRMED"),          # added
        ])

        prev_version = save_version(project.id, prev_analysis, [], db_path=db_path)
        new_version = save_version(project.id, new_analysis, [], db_path=db_path)
        record_change_history(project.id, new_version, prev_analysis, db_path=db_path)

        rows = list_change_history(project.id, db_path=db_path)
        assert rows, "list_change_history() returned no rows"

        for row in rows:
            assert isinstance(row.added, list), (
                f"row.added is {type(row.added).__name__!r}, expected list"
            )
            assert isinstance(row.modified, list), (
                f"row.modified is {type(row.modified).__name__!r}, expected list"
            )
            assert isinstance(row.removed, list), (
                f"row.removed is {type(row.removed).__name__!r}, expected list"
            )
            # Each element within the lists must be a plain string (requirement ID).
            for item in row.added:
                assert isinstance(item, str), (
                    f"row.added contains non-string element: {item!r}"
                )
            for item in row.modified:
                assert isinstance(item, str), (
                    f"row.modified contains non-string element: {item!r}"
                )
            for item in row.removed:
                assert isinstance(item, str), (
                    f"row.removed contains non-string element: {item!r}"
                )

        # Spot-check the actual values for this specific scenario.
        row = rows[0]
        assert set(row.added) == {"R3"}
        assert set(row.modified) == {"R1"}
        assert set(row.removed) == {"R2"}
    finally:
        try:
            os.unlink(db_path)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Test 3 — Property test: integration invariant for arbitrary Analysis pairs
#
# **Validates: Requirements 14.3**
# ---------------------------------------------------------------------------

_REQ_ID_POOL = [f"R{i}" for i in range(1, 11)]

_desc_text = st.text(
    alphabet=st.characters(
        blacklist_categories=("Cs",),
        blacklist_characters="\x00",
    ),
    min_size=1,
    max_size=80,
)
_status = st.sampled_from(["CONFIRMED", "UNCLEAR", "MISSING", "EXCLUDED"])

_req_spec = st.tuples(
    st.sampled_from(_REQ_ID_POOL),
    _desc_text,
    _status,
)
_req_spec_list = st.lists(_req_spec, min_size=1, max_size=10)


@given(prev_specs=_req_spec_list, new_specs=_req_spec_list)
@settings(max_examples=60, deadline=None)
def test_change_history_integration_invariant(
    prev_specs: list, new_specs: list
) -> None:
    """
    **Validates: Requirements 14.3**

    Property 21 (integration): For any two arbitrary Analysis objects, the
    diff stored and retrieved via record_change_history + list_change_history
    matches the reference formula:
      added    = new_ids − prev_ids
      removed  = prev_ids − new_ids
      modified = IDs in both where description or status changed

    Uses an isolated temporary file DB for each example (same as app.py usage).
    """
    prev_analysis = _make_analysis(prev_specs)
    new_analysis = _make_analysis(new_specs)

    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        init_db(db_path=db_path)
        project = create_project("prop21-integration", db_path=db_path)

        prev_version = save_version(project.id, prev_analysis, [], db_path=db_path)
        new_version = save_version(project.id, new_analysis, [], db_path=db_path)

        record_change_history(
            project.id, new_version, prev_analysis, db_path=db_path
        )

        rows = list_change_history(project.id, db_path=db_path)
        assert len(rows) == 1, f"Expected exactly 1 history row, got {len(rows)}"
        stored = rows[0]

        exp_added, exp_removed, exp_modified = _expected_diff(prev_analysis, new_analysis)

        assert set(stored.added) == exp_added, (
            f"Integration added mismatch: got {sorted(stored.added)!r}, "
            f"expected {sorted(exp_added)!r}"
        )
        assert set(stored.removed) == exp_removed, (
            f"Integration removed mismatch: got {sorted(stored.removed)!r}, "
            f"expected {sorted(exp_removed)!r}"
        )
        assert set(stored.modified) == exp_modified, (
            f"Integration modified mismatch: got {sorted(stored.modified)!r}, "
            f"expected {sorted(exp_modified)!r}"
        )

        # Mutual exclusivity — the three buckets must not overlap.
        assert not (set(stored.added) & set(stored.modified)), "added/modified overlap"
        assert not (set(stored.added) & set(stored.removed)), "added/removed overlap"
        assert not (set(stored.modified) & set(stored.removed)), "modified/removed overlap"

        # Version metadata must be correct.
        assert stored.version_number == new_version.version_number
        assert stored.version_id == new_version.id
        assert stored.project_id == project.id
        datetime.fromisoformat(stored.timestamp)   # must be valid ISO-8601

        # UI-readiness: all diff fields are plain Python lists of strings.
        for field_name, field_val in [
            ("added", stored.added),
            ("modified", stored.modified),
            ("removed", stored.removed),
        ]:
            assert isinstance(field_val, list), (
                f"stored.{field_name} is {type(field_val).__name__!r}, expected list"
            )
            for item in field_val:
                assert isinstance(item, str), (
                    f"stored.{field_name} contains non-string: {item!r}"
                )
    finally:
        try:
            os.unlink(db_path)
        except OSError:
            pass
