# Feature: briefready-2.0, Property 27: Scope freeze prevents direct requirement addition

"""
Property 27: Scope freeze prevents direct requirement addition
Validates: Requirements 16.6, 16.7

After set_scope_freeze() is called on a version:
  1. The versions table row for that version has scope_frozen = 1.
  2. Adding a new requirement MUST go through save_change_request() — it
     SHALL NOT be directly inserted into the versions table as a change to
     the frozen baseline (i.e. the analysis_json of the frozen version
     remains unchanged after scope freeze).
  3. Change requests saved via save_change_request() are stored with the
     correct frozen_version_id linking them to the frozen version.
  4. list_change_requests() returns only change requests for that
     project/frozen version, not baseline requirements.
"""

import sqlite3
import tempfile
import os

from hypothesis import given, settings
import hypothesis.strategies as st

from core.db import (
    init_db,
    create_project,
    save_version,
    set_scope_freeze,
    save_change_request,
    list_change_requests,
)
from core.schemas import Analysis, Requirement, ChangeRequest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _minimal_analysis() -> Analysis:
    """Return the simplest valid Analysis that satisfies min_length=1."""
    return Analysis(
        project_overview="baseline",
        requirements=[
            Requirement(
                id="R1",
                description="A baseline requirement",
                category="Functional",
                status="CONFIRMED",
            )
        ],
    )


def _get_scope_frozen_flag(db_path: str, version_id: int) -> int:
    """Read scope_frozen directly from the versions table (bypasses VersionRecord)."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT scope_frozen FROM versions WHERE id = ?", (version_id,)
    ).fetchone()
    conn.close()
    if row is None:
        raise ValueError(f"Version {version_id} not found in DB")
    return row["scope_frozen"]


def _get_analysis_json(db_path: str, version_id: int) -> str:
    """Read analysis_json directly from the versions table."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT analysis_json FROM versions WHERE id = ?", (version_id,)
    ).fetchone()
    conn.close()
    if row is None:
        raise ValueError(f"Version {version_id} not found in DB")
    return row["analysis_json"]


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

_safe_chars = st.characters(
    blacklist_categories=("Cs",),
    blacklist_characters="\x00",
)

_safe_text = st.text(
    alphabet=_safe_chars,
    min_size=1,
    max_size=100,
)

_cr_category = st.sampled_from(
    ["Functionality", "Design", "Security", "Budget", "Timeline", "Technical Constraints"]
)

_cr_description = st.text(
    alphabet=_safe_chars,
    min_size=1,
    max_size=200,
)

# A list of 1..5 change requests to verify isolation across multiple CRs.
_cr_count = st.integers(min_value=1, max_value=5)


# ---------------------------------------------------------------------------
# Property 27
# ---------------------------------------------------------------------------

@given(
    project_name=st.text(min_size=1, max_size=100).filter(lambda s: s.strip()),
    cr_descriptions=st.lists(_cr_description, min_size=1, max_size=5),
    cr_category=_cr_category,
)
@settings(max_examples=30, deadline=None)
def test_scope_freeze_prevents_direct_requirement_addition(
    project_name: str,
    cr_descriptions: list,
    cr_category: str,
) -> None:
    """
    **Validates: Requirements 16.6, 16.7**

    Property 27: Scope freeze prevents direct requirement addition

    After set_scope_freeze() is called on a version:

    1. The versions row has scope_frozen = 1  (Req 16.6 — freeze is recorded).
    2. The frozen version's analysis_json is unchanged after the freeze and
       after any subsequent save_change_request() calls  (Req 16.6 — baseline
       is not modified by new requirements added post-freeze).
    3. Each change request is stored with frozen_version_id == the frozen
       version's id  (Req 16.7 — CR is linked to the frozen version).
    4. list_change_requests() returns exactly the submitted CRs and no
       baseline requirements  (Req 16.7 — CRs are displayed separately).
    """
    # Feature: briefready-2.0, Property 27: Scope freeze prevents direct requirement addition

    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        # ── Setup: project + baseline version ──────────────────────────
        init_db(db_path=db_path)
        project = create_project(project_name, db_path=db_path)
        analysis = _minimal_analysis()
        version_record = save_version(project.id, analysis, [], db_path=db_path)
        version_id = version_record.id

        # Snapshot the analysis_json BEFORE the freeze so we can compare later.
        analysis_json_before = _get_analysis_json(db_path, version_id)

        # ── Step 1: Activate scope freeze ──────────────────────────────
        set_scope_freeze(project.id, version_id, db_path=db_path)

        # Assertion 1: scope_frozen flag is set to 1 in the DB.
        frozen_flag = _get_scope_frozen_flag(db_path, version_id)
        assert frozen_flag == 1, (
            f"Expected scope_frozen=1 after set_scope_freeze(), "
            f"got {frozen_flag!r} for version_id={version_id}"
        )

        # ── Step 2: Verify baseline analysis_json is unchanged after freeze ──
        analysis_json_after_freeze = _get_analysis_json(db_path, version_id)
        assert analysis_json_after_freeze == analysis_json_before, (
            "set_scope_freeze() must NOT modify the frozen version's "
            "analysis_json. The baseline changed unexpectedly."
        )

        # ── Step 3: Submit change requests via save_change_request() ───
        saved_crs = []
        for desc in cr_descriptions:
            cr = ChangeRequest(
                id="0",  # DB assigns the real id
                description=desc,
                category=cr_category,
                frozen_version_id=version_id,
                timestamp="2024-06-01T12:00:00+00:00",
            )
            saved = save_change_request(cr, db_path=db_path)
            saved_crs.append(saved)

        # Assertion 3a: every returned CR has frozen_version_id == version_id.
        for saved_cr in saved_crs:
            assert saved_cr.frozen_version_id == version_id, (
                f"Change request has frozen_version_id="
                f"{saved_cr.frozen_version_id!r}, expected {version_id!r}"
            )

        # ── Step 4: Verify list_change_requests() isolation ───────────
        returned_crs = list_change_requests(project.id, db_path=db_path)

        # Assertion 4a: count matches — no baseline requirements leak through.
        assert len(returned_crs) == len(cr_descriptions), (
            f"list_change_requests() returned {len(returned_crs)} items, "
            f"expected {len(cr_descriptions)} (one per submitted CR)"
        )

        # Assertion 4b: every returned CR belongs to the frozen version.
        for cr in returned_crs:
            assert cr.frozen_version_id == version_id, (
                f"list_change_requests() returned a CR with "
                f"frozen_version_id={cr.frozen_version_id!r}; "
                f"expected {version_id!r}"
            )

        # Assertion 4c: descriptions round-trip correctly.
        returned_descriptions = {cr.description for cr in returned_crs}
        expected_descriptions = set(cr_descriptions)
        assert returned_descriptions == expected_descriptions, (
            f"CR descriptions mismatch.\n"
            f"Expected: {expected_descriptions!r}\n"
            f"Got:      {returned_descriptions!r}"
        )

        # ── Step 5: Verify baseline is still unmodified after CRs ─────
        analysis_json_after_crs = _get_analysis_json(db_path, version_id)
        assert analysis_json_after_crs == analysis_json_before, (
            "save_change_request() must NOT modify the frozen version's "
            "analysis_json. The baseline changed after submitting CRs."
        )

    finally:
        try:
            os.unlink(db_path)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Deterministic unit examples (complement the property test)
# ---------------------------------------------------------------------------

def test_scope_freeze_unit_example() -> None:
    """
    Concrete example exercising the scope-freeze flow end-to-end.

    Validates: Requirements 16.6, 16.7
    """
    # Feature: briefready-2.0, Property 27: Scope freeze prevents direct requirement addition
    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        init_db(db_path=db_path)
        project = create_project("Unit Test Project", db_path=db_path)
        analysis = _minimal_analysis()
        version_record = save_version(project.id, analysis, [], db_path=db_path)
        version_id = version_record.id

        analysis_json_snapshot = _get_analysis_json(db_path, version_id)

        # Freeze scope.
        set_scope_freeze(project.id, version_id, db_path=db_path)

        # scope_frozen flag must be 1.
        assert _get_scope_frozen_flag(db_path, version_id) == 1

        # Baseline must be unchanged.
        assert _get_analysis_json(db_path, version_id) == analysis_json_snapshot

        # Submit two change requests.
        cr1 = save_change_request(
            ChangeRequest(
                id="0",
                description="Add dark mode support",
                category="Design",
                frozen_version_id=version_id,
                timestamp="2024-06-01T10:00:00+00:00",
            ),
            db_path=db_path,
        )
        cr2 = save_change_request(
            ChangeRequest(
                id="0",
                description="Add two-factor authentication",
                category="Security",
                frozen_version_id=version_id,
                timestamp="2024-06-01T11:00:00+00:00",
            ),
            db_path=db_path,
        )

        # Both CRs link to the frozen version.
        assert cr1.frozen_version_id == version_id
        assert cr2.frozen_version_id == version_id

        # list_change_requests returns exactly 2 CRs, no baseline reqs.
        crs = list_change_requests(project.id, db_path=db_path)
        assert len(crs) == 2
        descriptions = {cr.description for cr in crs}
        assert descriptions == {"Add dark mode support", "Add two-factor authentication"}
        for cr in crs:
            assert cr.frozen_version_id == version_id

        # Baseline still untouched.
        assert _get_analysis_json(db_path, version_id) == analysis_json_snapshot

    finally:
        try:
            os.unlink(db_path)
        except OSError:
            pass


def test_scope_freeze_multiple_projects_isolation() -> None:
    """
    Change requests from one project must not appear in another project's list.

    Validates: Requirements 16.7 (CRs displayed separately per project).
    """
    # Feature: briefready-2.0, Property 27: Scope freeze prevents direct requirement addition
    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        init_db(db_path=db_path)

        # Project A: freeze and add one CR.
        project_a = create_project("Project A", db_path=db_path)
        ver_a = save_version(project_a.id, _minimal_analysis(), [], db_path=db_path)
        set_scope_freeze(project_a.id, ver_a.id, db_path=db_path)
        save_change_request(
            ChangeRequest(
                id="0",
                description="CR for project A",
                category="Functionality",
                frozen_version_id=ver_a.id,
                timestamp="2024-07-01T09:00:00+00:00",
            ),
            db_path=db_path,
        )

        # Project B: freeze but add no CRs.
        project_b = create_project("Project B", db_path=db_path)
        ver_b = save_version(project_b.id, _minimal_analysis(), [], db_path=db_path)
        set_scope_freeze(project_b.id, ver_b.id, db_path=db_path)

        # Project A returns exactly 1 CR.
        crs_a = list_change_requests(project_a.id, db_path=db_path)
        assert len(crs_a) == 1, f"Expected 1 CR for project A, got {len(crs_a)}"
        assert crs_a[0].description == "CR for project A"

        # Project B returns 0 CRs.
        crs_b = list_change_requests(project_b.id, db_path=db_path)
        assert len(crs_b) == 0, f"Expected 0 CRs for project B, got {len(crs_b)}"

    finally:
        try:
            os.unlink(db_path)
        except OSError:
            pass
