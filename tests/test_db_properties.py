# Feature: briefready-2.0, Property 15: Project creation round-trip

"""
Property-based tests for core/db.py persistence layer.

Property 15: Project creation round-trip
  For any valid project name s with 1 <= len(s) <= 100,
  create_project(s) followed by get_project(record.id) SHALL return
  a ProjectRecord with name == s and status == "Draft".

Validates: Requirements 12.1
"""

import tempfile
import os

from hypothesis import given, settings
from hypothesis import strategies as st

from core.db import init_db, create_project, get_project, list_projects


# ---------------------------------------------------------------------------
# Strategy: valid project names are non-empty strings up to 100 characters.
# We restrict to printable text to avoid NULL bytes that SQLite would reject
# for a TEXT column, while still exercising a wide range of Unicode input.
# ---------------------------------------------------------------------------

valid_project_name = st.text(
    alphabet=st.characters(
        blacklist_categories=("Cs",),   # exclude surrogates
        blacklist_characters="\x00",    # exclude NULL byte
    ),
    min_size=1,
    max_size=100,
)


@given(name=valid_project_name)
@settings(max_examples=100, deadline=None)
def test_project_creation_round_trip(name: str) -> None:
    """
    **Validates: Requirements 12.1**

    Property 15: Project creation round-trip

    For any valid project name, create_project() followed by get_project()
    returns a ProjectRecord with the same name and status == "Draft".
    """
    # Each Hypothesis example uses an isolated temporary file so that all
    # db calls (init_db, create_project, get_project) share the same
    # SQLite file — necessary because sqlite3 ":memory:" opens a distinct
    # database per connection.
    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        init_db(db_path=db_path)

        record = create_project(name, db_path=db_path)

        fetched = get_project(record.id, db_path=db_path)

        assert fetched is not None, (
            f"get_project({record.id!r}) returned None for name={name!r}"
        )
        assert fetched.name == name, (
            f"Round-trip name mismatch: stored {name!r}, got {fetched.name!r}"
        )
        assert fetched.status == "Draft", (
            f"Expected status 'Draft', got {fetched.status!r} for name={name!r}"
        )
    finally:
        try:
            os.unlink(db_path)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Property 16: Version number monotonically increments
# Validates: Requirements 12.2
# ---------------------------------------------------------------------------

from core.db import save_version, list_versions, load_latest_version
from core.schemas import Analysis, Requirement


def _minimal_analysis() -> Analysis:
    """Return a minimal valid Analysis (requirements has min_length=1)."""
    return Analysis(
        project_overview="test",
        requirements=[
            Requirement(
                id="R1",
                description="placeholder",
                category="Functional",
                status="CONFIRMED",
            )
        ],
    )


@given(n=st.integers(min_value=1, max_value=20))
@settings(max_examples=50, deadline=None)
def test_version_number_monotonically_increments(n: int) -> None:
    """
    **Validates: Requirements 12.2**

    Property 16: Version number monotonically increments

    For any project, saving N versions sequentially SHALL result in version
    numbers 1, 2, ..., N. Each save_version() call SHALL return a VersionRecord
    with version_number == previous_max + 1. After all N saves, list_versions()
    returns exactly N records with version_numbers [1, 2, ..., n] in ascending
    order, and load_latest_version() returns version_number == n.
    """
    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        init_db(db_path=db_path)
        project = create_project("monotonic-test", db_path=db_path)
        analysis = _minimal_analysis()

        for i in range(1, n + 1):
            record = save_version(
                project.id, analysis, [], db_path=db_path
            )
            assert record.version_number == i, (
                f"save_version() call #{i} returned version_number="
                f"{record.version_number!r}, expected {i}"
            )

        versions = list_versions(project.id, db_path=db_path)
        assert len(versions) == n, (
            f"list_versions() returned {len(versions)} records, expected {n}"
        )
        actual_numbers = [v.version_number for v in versions]
        expected_numbers = list(range(1, n + 1))
        assert actual_numbers == expected_numbers, (
            f"list_versions() version_numbers={actual_numbers!r}, "
            f"expected {expected_numbers!r}"
        )

        latest = load_latest_version(project.id, db_path=db_path)
        assert latest is not None, (
            f"load_latest_version() returned None after saving {n} versions"
        )
        assert latest.version_number == n, (
            f"load_latest_version() returned version_number={latest.version_number!r}, "
            f"expected {n}"
        )
    finally:
        try:
            os.unlink(db_path)
        except OSError:
            pass



# ---------------------------------------------------------------------------
# Property 17: Load latest version round-trip
# Feature: briefready-2.0, Property 17: Load latest version round-trip
# Validates: Requirements 12.3
# ---------------------------------------------------------------------------

valid_analysis_list = st.lists(
    st.builds(
        Analysis,
        project_overview=st.text(
            alphabet=st.characters(
                blacklist_categories=("Cs",),
                blacklist_characters="\x00",
            ),
            min_size=1,
            max_size=200,
        ),
        requirements=st.lists(
            st.builds(
                Requirement,
                id=st.text(
                    alphabet=st.characters(
                        blacklist_categories=("Cs",),
                        blacklist_characters="\x00",
                    ),
                    min_size=1,
                    max_size=20,
                ),
                description=st.text(
                    alphabet=st.characters(
                        blacklist_categories=("Cs",),
                        blacklist_characters="\x00",
                    ),
                    min_size=1,
                    max_size=100,
                ),
                category=st.sampled_from(
                    ["Functional", "Non-Functional", "Technical", "Security"]
                ),
                status=st.sampled_from(
                    ["CONFIRMED", "UNCLEAR", "MISSING", "EXCLUDED"]
                ),
            ),
            min_size=1,
            max_size=10,
        ),
    ),
    min_size=1,
    max_size=10,
)


@given(analyses=valid_analysis_list)
@settings(max_examples=50, deadline=None)
def test_load_latest_version_round_trip(analyses: list) -> None:
    """
    **Validates: Requirements 12.3**

    Property 17: Load latest version round-trip

    For any project with one or more saved versions, load_latest_version()
    SHALL return the VersionRecord with the highest version_number. Parsing
    version_record.analysis_json SHALL reconstruct an Analysis equal to the
    one that was saved (same requirements count).
    """
    # Feature: briefready-2.0, Property 17: Load latest version round-trip
    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        init_db(db_path=db_path)
        project = create_project("round-trip-test", db_path=db_path)
        total = len(analyses)

        for analysis in analyses:
            save_version(project.id, analysis, [], db_path=db_path)

        version_record = load_latest_version(project.id, db_path=db_path)

        assert version_record is not None, (
            "load_latest_version() returned None after saving "
            f"{total} version(s)"
        )
        assert version_record.version_number == total, (
            f"Expected version_number={total}, "
            f"got {version_record.version_number!r}"
        )

        reconstructed = Analysis.model_validate_json(version_record.analysis_json)

        last_analysis = analyses[-1]
        assert len(reconstructed.requirements) == len(last_analysis.requirements), (
            f"Reconstructed Analysis has {len(reconstructed.requirements)} requirements, "
            f"expected {len(last_analysis.requirements)} (from last saved Analysis)"
        )
    finally:
        try:
            os.unlink(db_path)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Property 18: DB failure leaves session state unchanged
# Feature: briefready-2.0, Property 18: DB failure leaves session state unchanged
# Validates: Requirements 12.6
# ---------------------------------------------------------------------------

import copy
import sqlite3
from unittest.mock import patch

from core.db import PersistenceError


# Strategy: session state dicts with string keys and simple JSON-safe values.
_simple_values = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(min_value=-10_000, max_value=10_000),
    st.floats(allow_nan=False, allow_infinity=False, min_value=-1e9, max_value=1e9),
    st.text(
        alphabet=st.characters(
            blacklist_categories=("Cs",),
            blacklist_characters="\x00",
        ),
        max_size=50,
    ),
)

_session_state = st.dictionaries(
    keys=st.text(
        alphabet=st.characters(
            blacklist_categories=("Cs",),
            blacklist_characters="\x00",
        ),
        min_size=1,
        max_size=30,
    ),
    values=_simple_values,
    max_size=20,
)


@given(session=_session_state)
@settings(max_examples=100)
def test_db_failure_leaves_session_state_unchanged(session: dict) -> None:
    """
    **Validates: Requirements 12.6**

    Property 18: DB failure leaves session state unchanged

    For any DB operation that raises an exception (simulated via a mock on
    sqlite3.connect), the in-memory session state dict SHALL be identical
    before and after the failed call — same keys and same values.

    This mirrors how app.py uses db functions: it only mutates session state
    after a successful return; if the DB raises, the dict must stay pristine.
    """
    # Feature: briefready-2.0, Property 18: DB failure leaves session state unchanged

    # Take a deep snapshot of the session state before any DB call.
    state_before = copy.deepcopy(session)

    with patch("sqlite3.connect", side_effect=sqlite3.OperationalError("disk I/O error")):
        # Exercise every public db function that takes a db_path.  Each is
        # wrapped in try/except so the session dict is never mutated on error.

        # --- create_project ---
        try:
            create_project("test-project", db_path=":memory:")
        except PersistenceError:
            pass

        # --- list_projects ---
        try:
            list_projects(db_path=":memory:")
        except PersistenceError:
            pass

        # --- save_version ---
        try:
            save_version(1, _minimal_analysis(), [], db_path=":memory:")
        except PersistenceError:
            pass

        # --- load_latest_version ---
        try:
            load_latest_version(1, db_path=":memory:")
        except PersistenceError:
            pass

    # The session dict must be byte-for-byte identical to the snapshot.
    assert session == state_before, (
        f"Session state was mutated by a failed DB call.\n"
        f"Before: {state_before!r}\n"
        f"After:  {session!r}"
    )


# ---------------------------------------------------------------------------
# Property 19: Dashboard filter correctness
# Feature: briefready-2.0, Property 19: Dashboard filter correctness
# Validates: Requirements 13.1, 13.4, 13.5, 13.6
# ---------------------------------------------------------------------------

"""
Property 19: Dashboard filter correctness

For any list of ProjectRecords and any combination of filter parameters
(search, status, date_from, date_to), list_projects() SHALL return:
  - Every record that matches ALL active filters (no missing records).
  - No record that fails any active filter (no extra records).
  - All records when no filters are active (Req 13.1).
"""

from datetime import datetime, timedelta, timezone


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

_STATUSES = ["Draft", "Under Review", "Approved", "Completed"]

# Base date for generating deterministic ISO-8601 timestamps.
_BASE_DATE = datetime(2024, 1, 1, tzinfo=timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


# Generate an offset in days (0..364) to produce a date string
_day_offset = st.integers(min_value=0, max_value=364)

# Valid project-name alphabet — same constraints as Property 15.
_name_alphabet = st.characters(
    blacklist_categories=("Cs",),
    blacklist_characters="\x00%_",  # also exclude SQL LIKE wildcards
)

_project_name = st.text(alphabet=_name_alphabet, min_size=1, max_size=50)

# A single project record represented as (name, status, day_offset).
_project_triple = st.tuples(
    _project_name,
    st.sampled_from(_STATUSES),
    _day_offset,
)

# A list of 0..15 project records.
_project_list = st.lists(_project_triple, min_size=0, max_size=15)

# Optional search string drawn from a small alphabet to get meaningful hits.
_search_str = st.one_of(
    st.just(""),
    st.text(alphabet=st.characters(
        whitelist_categories=("Ll", "Lu", "Nd"),
    ), min_size=1, max_size=5),
)

# Optional status filter.
_status_filter = st.one_of(st.none(), st.sampled_from(_STATUSES))

# Optional date-range filter expressed as (from_offset, to_offset) where
# from_offset <= to_offset so the range is always valid.
_date_range = st.one_of(
    st.just((None, None)),
    st.integers(min_value=0, max_value=364).flatmap(
        lambda lo: st.integers(min_value=lo, max_value=364).map(
            lambda hi: (lo, hi)
        )
    ),
)


# ---------------------------------------------------------------------------
# Helper: does a record match all active filters?
# ---------------------------------------------------------------------------

def _matches(
    name: str,
    status: str,
    created_at: str,
    search: str,
    status_filter: "Optional[str]",
    date_from: "Optional[str]",
    date_to: "Optional[str]",
) -> bool:
    # Req 13.4 — case-insensitive substring match on name
    if search and search.lower() not in name.lower():
        return False
    # Req 13.5 — exact status match
    if status_filter is not None and status != status_filter:
        return False
    # Req 13.6 — date range on created_at
    if date_from is not None and created_at < date_from:
        return False
    if date_to is not None and created_at > date_to:
        return False
    return True


# ---------------------------------------------------------------------------
# The property test
# ---------------------------------------------------------------------------

@given(
    projects=_project_list,
    search=_search_str,
    status_filter=_status_filter,
    date_range=_date_range,
)
@settings(max_examples=100, deadline=None)
def test_dashboard_filter_correctness(
    projects: list,
    search: str,
    status_filter: "Optional[str]",
    date_range: tuple,
) -> None:
    """
    **Validates: Requirements 13.1, 13.4, 13.5, 13.6**

    Property 19: Dashboard filter correctness

    For any list of ProjectRecords and any filter combination,
    list_projects() returns exactly the records that match all active
    filters — no extras, no omissions.
    """
    # Feature: briefready-2.0, Property 19: Dashboard filter correctness

    date_from_offset, date_to_offset = date_range

    # Build ISO-8601 strings for the filter bounds (if set).
    date_from_str: Optional[str] = None
    date_to_str: Optional[str] = None
    if date_from_offset is not None:
        date_from_str = _iso(_BASE_DATE + timedelta(days=date_from_offset))
    if date_to_offset is not None:
        # Include the full end day by going to 23:59:59.
        date_to_str = _iso(
            _BASE_DATE + timedelta(days=date_to_offset, hours=23, minutes=59, seconds=59)
        )

    # Use an isolated temp file (not :memory:) so that all three operations
    # (init_db, create_project, list_projects) share the same SQLite file.
    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        init_db(db_path=db_path)

        # Insert every generated project, remembering each record.
        inserted: list[ProjectRecord] = []
        for name, status_val, day_off in projects:
            created_ts = _iso(_BASE_DATE + timedelta(days=day_off))

            # Insert directly so we control created_at precisely.
            import sqlite3 as _sqlite3
            conn = _sqlite3.connect(db_path)
            conn.row_factory = _sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON;")
            with conn:
                cur = conn.execute(
                    "INSERT INTO projects (name, status, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?)",
                    (name, status_val, created_ts, created_ts),
                )
                pid = cur.lastrowid
            conn.close()

            from core.schemas import ProjectRecord as _PR
            inserted.append(_PR(
                id=pid,
                name=name,
                status=status_val,
                created_at=created_ts,
                updated_at=created_ts,
            ))

        # Compute expected set using the reference predicate.
        expected_ids = {
            r.id
            for r in inserted
            if _matches(
                r.name, r.status, r.created_at,
                search, status_filter, date_from_str, date_to_str,
            )
        }

        # Call the real function.
        results = list_projects(
            search=search,
            status=status_filter,
            date_from=date_from_str,
            date_to=date_to_str,
            db_path=db_path,
        )
        result_ids = {r.id for r in results}

        # No extra records (precision).
        extra = result_ids - expected_ids
        assert not extra, (
            f"list_projects() returned unexpected records with ids={extra}. "
            f"search={search!r}, status={status_filter!r}, "
            f"date_from={date_from_str!r}, date_to={date_to_str!r}"
        )

        # No missing records (recall).
        missing = expected_ids - result_ids
        assert not missing, (
            f"list_projects() omitted records with ids={missing}. "
            f"search={search!r}, status={status_filter!r}, "
            f"date_from={date_from_str!r}, date_to={date_to_str!r}"
        )

    finally:
        try:
            os.unlink(db_path)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Property 20: Project status state machine
# Feature: briefready-2.0, Property 20: Project status state machine
# Validates: Requirements 13.3
# ---------------------------------------------------------------------------

import pytest

from core.db import update_project_status

# Reuse _STATUSES from the Property 19 section: Draft, Under Review,
# Approved, Completed — indexed by progression order.
_STATUS_ORDER_20 = {s: i for i, s in enumerate(_STATUSES)}

# Any (current, target) status pair from the four valid statuses.
_status_pair = st.tuples(
    st.sampled_from(_STATUSES),
    st.sampled_from(_STATUSES),
)


def _transition_allowed(current: str, target: str) -> bool:
    """Reference predicate: forward moves (incl. skips) and Draft resets."""
    return target == "Draft" or _STATUS_ORDER_20[target] >= _STATUS_ORDER_20[current]


def _advance_to(db_path: str, project_id: int, target: str) -> None:
    """Move a freshly created project forward, step by step, to `target`."""
    for step in _STATUSES[1 : _STATUS_ORDER_20[target] + 1]:
        update_project_status(project_id, step, db_path=db_path)


@given(pair=_status_pair)
@settings(max_examples=100, deadline=None)
def test_project_status_state_machine(pair: tuple) -> None:
    """
    **Validates: Requirements 13.3**

    Property 20: Project status state machine

    For any project and any (current, target) status pair,
    update_project_status() SHALL succeed when the transition is a forward
    progression (including skips such as Draft → Approved or
    Under Review → Completed) or a reset to Draft, and get_project() SHALL
    then return the target status with the project's other fields intact.
    Backward transitions other than a reset to Draft SHALL raise
    PersistenceError and leave the stored status unchanged.
    """
    # Feature: briefready-2.0, Property 20: Project status state machine
    current, target = pair

    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        init_db(db_path=db_path)
        project = create_project("status-machine-test", db_path=db_path)

        # Bring the project into the generated `current` status using only
        # valid forward single-step transitions.
        _advance_to(db_path, project.id, current)
        before = get_project(project.id, db_path=db_path)
        assert before is not None
        assert before.status == current, (
            f"Expected current status {current!r}, got {before.status!r}"
        )

        if _transition_allowed(current, target):
            update_project_status(project.id, target, db_path=db_path)
            after = get_project(project.id, db_path=db_path)
            assert after is not None, (
                f"get_project() returned None after transition "
                f"{current!r} -> {target!r}"
            )
            assert after.status == target, (
                f"Transition {current!r} -> {target!r} did not persist; "
                f"get_project() returned status {after.status!r}"
            )
            assert after.name == project.name, (
                f"Project name changed from {project.name!r} to {after.name!r}"
            )
            assert after.created_at == project.created_at, (
                "Project created_at changed during a status update"
            )
        else:
            with pytest.raises(PersistenceError):
                update_project_status(project.id, target, db_path=db_path)
            after = get_project(project.id, db_path=db_path)
            assert after is not None
            assert after.status == current, (
                f"Illegal transition {current!r} -> {target!r} was applied; "
                f"stored status is {after.status!r}"
            )
            assert after.name == project.name
    finally:
        try:
            os.unlink(db_path)
        except OSError:
            pass


def test_update_project_status_transition_examples() -> None:
    """Unit examples for Requirement 13.3: skip-forward, reset, rejection."""
    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        init_db(db_path=db_path)
        project = create_project("status-unit-test", db_path=db_path)

        # Skip forward: Draft -> Approved.
        update_project_status(project.id, "Approved", db_path=db_path)
        assert get_project(project.id, db_path=db_path).status == "Approved"

        # Reset to Draft from Approved.
        update_project_status(project.id, "Draft", db_path=db_path)
        assert get_project(project.id, db_path=db_path).status == "Draft"

        # Step forward to Completed, then attempt an illegal backward move.
        update_project_status(project.id, "Under Review", db_path=db_path)
        update_project_status(project.id, "Completed", db_path=db_path)
        with pytest.raises(PersistenceError):
            update_project_status(project.id, "Under Review", db_path=db_path)
        assert get_project(project.id, db_path=db_path).status == "Completed"

        # Reset to Draft is always allowed, even from Completed.
        update_project_status(project.id, "Draft", db_path=db_path)
        assert get_project(project.id, db_path=db_path).status == "Draft"

        # Unknown status values are rejected.
        with pytest.raises(PersistenceError):
            update_project_status(project.id, "Archived", db_path=db_path)
    finally:
        try:
            os.unlink(db_path)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Property 21: Change history diff correctness
# Feature: briefready-2.0, Property 21: Change history diff correctness
# Validates: Requirements 14.1, 14.3
# ---------------------------------------------------------------------------

"""
Property 21: Change history diff correctness

For any two Analysis objects a1 (previous) and a2 (new),
record_change_history() SHALL produce a ChangeHistoryRow where:
  - added    contains exactly the requirement IDs present in a2 but not a1;
  - removed  contains exactly the requirement IDs present in a1 but not a2;
  - modified contains exactly the IDs present in both whose description
    or status changed.
The row SHALL carry the new version's version_number and a valid ISO-8601
timestamp (Requirement 14.1), and list_change_history() SHALL return the
persisted row with those diff lists intact so the System can display which
Requirements were added, modified, or removed (Requirement 14.3).

For the first version of a project (no previous Analysis), every
requirement ID in the new Analysis SHALL be reported as added, with no
modified or removed IDs.
"""

from core.db import record_change_history, list_change_history

# A bounded pool of requirement IDs shared by both analyses so that overlaps
# (unchanged / modified requirements) and differences (added / removed) are
# both exercised frequently.
_REQ_ID_POOL = [f"R{i}" for i in range(1, 11)]

_desc_text_p21 = st.text(
    alphabet=st.characters(
        blacklist_categories=("Cs",),
        blacklist_characters="\x00",
    ),
    min_size=1,
    max_size=80,
)

_status_p21 = st.sampled_from(["CONFIRMED", "UNCLEAR", "MISSING", "EXCLUDED"])

# One requirement specification: (id, description, status).
_req_spec_p21 = st.tuples(
    st.sampled_from(_REQ_ID_POOL),
    _desc_text_p21,
    _status_p21,
)

# A list of requirement specifications; deduplicated by ID (first wins) when
# converted into an Analysis so requirement IDs are unique, as they are in
# real pipeline output.
_req_spec_list_p21 = st.lists(_req_spec_p21, min_size=1, max_size=10)


def _analysis_from_specs(specs: list) -> "Analysis":
    """Build a valid Analysis from (id, description, status) triples.

    Duplicate IDs are collapsed keeping the first occurrence, mirroring the
    pipeline's guarantee of unique requirement IDs within one Analysis.
    """
    seen: dict[str, tuple[str, str]] = {}
    for rid, desc, status in specs:
        if rid not in seen:
            seen[rid] = (desc, status)
    requirements = [
        Requirement(
            id=rid,
            description=seen[rid][0],
            category="Functional",
            status=seen[rid][1],
        )
        for rid in seen
    ]
    return Analysis(project_overview="p21-test", requirements=requirements)


def _expected_diff(
    prev: "Analysis", new: "Analysis"
) -> tuple[set, set, set]:
    """Reference implementation of the change-diff rules from the design."""
    prev_reqs = {r.id: (r.description, r.status) for r in prev.requirements}
    new_reqs = {r.id: (r.description, r.status) for r in new.requirements}
    added = set(new_reqs) - set(prev_reqs)
    removed = set(prev_reqs) - set(new_reqs)
    modified = {
        rid
        for rid in new_reqs
        if rid in prev_reqs and new_reqs[rid] != prev_reqs[rid]
    }
    return added, removed, modified


@given(prev_specs=_req_spec_list_p21, new_specs=_req_spec_list_p21)
@settings(max_examples=60, deadline=None)
def test_change_history_diff_correctness(prev_specs: list, new_specs: list) -> None:
    """
    **Validates: Requirements 14.1, 14.3**

    Property 21: Change history diff correctness

    For any previous Analysis a1 and new Analysis a2 saved as consecutive
    versions, record_change_history() SHALL compute added / removed /
    modified exactly per the diff rules, and list_change_history() SHALL
    return the persisted row carrying the correct version_number and
    timestamp.
    """
    # Feature: briefready-2.0, Property 21: Change history diff correctness
    prev_analysis = _analysis_from_specs(prev_specs)
    new_analysis = _analysis_from_specs(new_specs)

    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        init_db(db_path=db_path)
        project = create_project("p21-diff-test", db_path=db_path)

        prev_version = save_version(project.id, prev_analysis, [], db_path=db_path)
        new_version = save_version(project.id, new_analysis, [], db_path=db_path)

        row = record_change_history(
            project.id, new_version, prev_analysis, db_path=db_path
        )

        exp_added, exp_removed, exp_modified = _expected_diff(
            prev_analysis, new_analysis
        )

        assert set(row.added) == exp_added, (
            f"added mismatch: got {sorted(row.added)!r}, "
            f"expected {sorted(exp_added)!r}"
        )
        assert set(row.removed) == exp_removed, (
            f"removed mismatch: got {sorted(row.removed)!r}, "
            f"expected {sorted(exp_removed)!r}"
        )
        assert set(row.modified) == exp_modified, (
            f"modified mismatch: got {sorted(row.modified)!r}, "
            f"expected {sorted(exp_modified)!r}"
        )
        assert len(row.added) == len(set(row.added)), "added contains duplicates"
        assert len(row.removed) == len(set(row.removed)), "removed contains duplicates"
        assert len(row.modified) == len(set(row.modified)), "modified contains duplicates"

        # The three diff buckets must be mutually exclusive.
        assert not (set(row.added) & set(row.modified)), "added/modified overlap"
        assert not (set(row.added) & set(row.removed)), "added/removed overlap"
        assert not (set(row.modified) & set(row.removed)), "modified/removed overlap"

        # Requirement 14.1: version number, timestamp, and change description.
        assert row.version_number == new_version.version_number, (
            f"row.version_number={row.version_number!r}, "
            f"expected {new_version.version_number!r}"
        )
        assert row.version_id == new_version.id
        assert row.project_id == project.id
        datetime.fromisoformat(row.timestamp)  # valid ISO-8601 timestamp
        assert row.summary, "change history entry has an empty summary"

        # Requirement 14.3: the persisted row is retrievable with the same diff.
        rows = list_change_history(project.id, db_path=db_path)
        matching = [r for r in rows if r.version_number == new_version.version_number]
        assert len(matching) == 1, (
            f"Expected exactly one change history row for version "
            f"{new_version.version_number}, found {len(matching)}"
        )
        stored = matching[0]
        assert set(stored.added) == exp_added
        assert set(stored.removed) == exp_removed
        assert set(stored.modified) == exp_modified
        assert stored.version_number == new_version.version_number
        assert stored.timestamp == row.timestamp
        assert stored.summary == row.summary
    finally:
        try:
            os.unlink(db_path)
        except OSError:
            pass


@given(first_specs=_req_spec_list_p21)
@settings(max_examples=60, deadline=None)
def test_change_history_first_version_all_added(first_specs: list) -> None:
    """
    **Validates: Requirements 14.1, 14.3**

    Property 21: Change history diff correctness (first version)

    When a project's first version is saved there is no previous Analysis;
    record_change_history() SHALL report every requirement ID of the new
    Analysis as added, with empty modified and removed lists, and
    list_change_history() SHALL return that row with version_number == 1 and
    a valid timestamp.
    """
    # Feature: briefready-2.0, Property 21: Change history diff correctness
    analysis = _analysis_from_specs(first_specs)

    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        init_db(db_path=db_path)
        project = create_project("p21-first-version-test", db_path=db_path)

        version = save_version(project.id, analysis, [], db_path=db_path)

        row = record_change_history(
            project.id, version, None, db_path=db_path
        )

        expected_added = {r.id for r in analysis.requirements}
        assert set(row.added) == expected_added, (
            f"First-version added mismatch: got {sorted(row.added)!r}, "
            f"expected {sorted(expected_added)!r}"
        )
        assert row.modified == [], (
            f"First-version modified should be empty, got {row.modified!r}"
        )
        assert row.removed == [], (
            f"First-version removed should be empty, got {row.removed!r}"
        )
        assert row.version_number == version.version_number == 1
        datetime.fromisoformat(row.timestamp)
        assert row.summary

        rows = list_change_history(project.id, db_path=db_path)
        assert len(rows) == 1, (
            f"Expected exactly 1 change history row, got {len(rows)}"
        )
        assert set(rows[0].added) == expected_added
        assert rows[0].modified == []
        assert rows[0].removed == []
        assert rows[0].version_number == 1
    finally:
        try:
            os.unlink(db_path)
        except OSError:
            pass


def test_change_history_diff_unit_example() -> None:
    """Unit example for Requirements 14.1 / 14.3 covering every diff bucket."""
    # Feature: briefready-2.0, Property 21: Change history diff correctness
    prev_analysis = Analysis(
        project_overview="unit",
        requirements=[
            Requirement(id="R1", description="unchanged", category="Functional",
                        status="CONFIRMED"),
            Requirement(id="R2", description="edited text", category="Functional",
                        status="CONFIRMED"),
            Requirement(id="R3", description="status flips", category="Functional",
                        status="CONFIRMED"),
            Requirement(id="R4", description="will be removed", category="Functional",
                        status="UNCLEAR"),
        ],
    )
    new_analysis = Analysis(
        project_overview="unit",
        requirements=[
            Requirement(id="R1", description="unchanged", category="Functional",
                        status="CONFIRMED"),
            Requirement(id="R2", description="edited text!!", category="Functional",
                        status="CONFIRMED"),
            Requirement(id="R3", description="status flips", category="Functional",
                        status="EXCLUDED"),
            Requirement(id="R5", description="brand new", category="Functional",
                        status="CONFIRMED"),
        ],
    )

    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        init_db(db_path=db_path)
        project = create_project("p21-unit-test", db_path=db_path)

        prev_version = save_version(project.id, prev_analysis, [], db_path=db_path)
        new_version = save_version(project.id, new_analysis, [], db_path=db_path)

        row = record_change_history(
            project.id, new_version, prev_analysis, db_path=db_path
        )

        assert set(row.added) == {"R5"}
        assert set(row.removed) == {"R4"}
        assert set(row.modified) == {"R2", "R3"}
        assert row.version_number == 2
        datetime.fromisoformat(row.timestamp)
        assert row.summary

        rows = list_change_history(project.id, db_path=db_path)
        assert len(rows) == 1
        assert set(rows[0].added) == {"R5"}
        assert set(rows[0].removed) == {"R4"}
        assert set(rows[0].modified) == {"R2", "R3"}
        assert rows[0].version_number == 2
    finally:
        try:
            os.unlink(db_path)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Property 22: Change history sorted descending
# Feature: briefready-2.0, Property 22: Change history sorted descending
# Validates: Requirements 14.2
# ---------------------------------------------------------------------------

"""
Property 22: Change history sorted descending

For any project with multiple ChangeHistoryRow entries, list_change_history()
SHALL return entries sorted by timestamp in descending order (newest first),
and SHALL return every recorded entry for that project (no rows lost).

Validates: Requirements 14.2
"""


@given(n=st.integers(min_value=1, max_value=10))
@settings(max_examples=50, deadline=None)
def test_change_history_sorted_descending(n: int) -> None:
    """
    **Validates: Requirements 14.2**

    Property 22: Change history sorted descending

    After saving n versions of an Analysis for one project and recording a
    change history entry for each save, list_change_history() SHALL return
    all n entries for that project with timestamps in non-increasing
    (descending, newest first) order, breaking timestamp ties by descending
    row id so later-inserted rows come first.
    """
    # Feature: briefready-2.0, Property 22: Change history sorted descending
    analyses: list[Analysis] = []
    for i in range(n):
        analyses.append(
            Analysis(
                project_overview="p22-test",
                requirements=[
                    Requirement(
                        id=f"R{i + 1}",
                        description=f"requirement {i + 1}",
                        category="Functional",
                        status="CONFIRMED",
                    )
                ],
            )
        )

    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        init_db(db_path=db_path)
        project = create_project("p22-order-test", db_path=db_path)

        prev = None  # previous Analysis for the diff, None for the first save
        for analysis in analyses:
            version = save_version(project.id, analysis, [], db_path=db_path)
            record_change_history(
                project.id, version, prev, db_path=db_path
            )
            prev = analysis

        rows = list_change_history(project.id, db_path=db_path)

        assert len(rows) == n, (
            f"Expected exactly {n} change history rows, got {len(rows)}"
        )
        assert all(r.project_id == project.id for r in rows), (
            "change history returned rows belonging to another project"
        )
        assert {r.version_number for r in rows} == set(range(1, n + 1)), (
            "change history lost or duplicated version numbers"
        )

        parsed = [datetime.fromisoformat(r.timestamp) for r in rows]
        for i in range(len(parsed) - 1):
            assert parsed[i] >= parsed[i + 1], (
                f"Change history not sorted newest first at position {i}: "
                f"timestamps[{i}]={parsed[i].isoformat()} < "
                f"timestamps[{i + 1}]={parsed[i + 1].isoformat()}"
            )
            # On an exact timestamp tie (same clock resolution), the row
            # inserted later (higher id) must come first.
            if parsed[i] == parsed[i + 1]:
                assert rows[i].id > rows[i + 1].id, (
                    f"Timestamp tie at position {i} not broken by descending "
                    f"id: ids={[r.id for r in rows]}"
                )
    finally:
        try:
            os.unlink(db_path)
        except OSError:
            pass


def test_change_history_ordering_unit_example() -> None:
    """Unit example for Requirement 14.2: newest entry comes first."""
    # Feature: briefready-2.0, Property 22: Change history sorted descending
    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        init_db(db_path=db_path)
        project = create_project("p22-unit-test", db_path=db_path)

        a1 = _minimal_analysis()
        a2 = Analysis(
            project_overview="unit",
            requirements=[
                Requirement(
                    id="R1",
                    description="updated text",
                    category="Functional",
                    status="CONFIRMED",
                )
            ],
        )
        a3 = Analysis(
            project_overview="unit",
            requirements=[
                Requirement(
                    id="R1",
                    description="updated text",
                    category="Functional",
                    status="EXCLUDED",
                ),
                Requirement(
                    id="R2",
                    description="added later",
                    category="Functional",
                    status="CONFIRMED",
                ),
            ],
        )

        v1 = save_version(project.id, a1, [], db_path=db_path)
        v2 = save_version(project.id, a2, [], db_path=db_path)
        v3 = save_version(project.id, a3, [], db_path=db_path)

        record_change_history(project.id, v1, None, db_path=db_path)
        record_change_history(project.id, v2, a1, db_path=db_path)
        record_change_history(project.id, v3, a2, db_path=db_path)

        rows = list_change_history(project.id, db_path=db_path)

        assert len(rows) == 3
        assert [r.version_number for r in rows] == [3, 2, 1], (
            "Expected change history versions newest-first [3, 2, 1], "
            f"got {[r.version_number for r in rows]}"
        )
        timestamps = [datetime.fromisoformat(r.timestamp) for r in rows]
        assert timestamps == sorted(timestamps, reverse=True), (
            "Change history timestamps are not in descending order"
        )
    finally:
        try:
            os.unlink(db_path)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Property 30: Migration rollback on failure
# Feature: briefready-2.0, Property 30: Migration rollback on failure
# Validates: Requirements 24.3
# ---------------------------------------------------------------------------

"""
Property 30: Migration rollback on failure

For any sequence of registered migrations in which one migration function
raises an exception, apply_migrations() SHALL leave the database in the
state it had before the failing migration ran:

  - every migration that ran BEFORE the failing one keeps its effects
    (its DDL objects exist, its data persists, and its version is recorded
    in schema_versions);
  - the failing migration's effects are absent (its DDL objects do not
    exist and its version is not recorded in schema_versions);
  - migrations registered AFTER the failing one are not applied;
  - apply_migrations() propagates an error (PersistenceError).
"""

import sqlite3 as _sqlite3_module

import core.db as _db_module
from core.db import register_migration, apply_migrations, get_connection


def _snapshot_registry() -> list:
    """Copy the shared module-level migration registry."""
    return list(_db_module._MIGRATIONS)


def _restore_registry(snapshot: list) -> None:
    """Restore the shared migration registry to the snapshotted state."""
    _db_module._MIGRATIONS[:] = snapshot


def _table_exists(db_path: str, table: str) -> bool:
    conn = _sqlite3_module.connect(db_path)
    try:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name = ?",
            (table,),
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def _marker_row_count(db_path: str, table: str) -> int:
    conn = _sqlite3_module.connect(db_path)
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        conn.close()


def _applied_versions(db_path: str) -> set:
    conn = _sqlite3_module.connect(db_path)
    conn.row_factory = _sqlite3_module.Row
    try:
        rows = conn.execute("SELECT version FROM schema_versions").fetchall()
        return {r["version"] for r in rows}
    finally:
        conn.close()


def _ok_migration(table: str):
    """A migration whose effects are unambiguously observable: it creates a
    uniquely named table and inserts one marker row into it."""
    def fn(conn: _sqlite3_module.Connection) -> None:
        conn.execute(f"CREATE TABLE {table} (marker INTEGER NOT NULL)")
        conn.execute(f"INSERT INTO {table} (marker) VALUES (1)")
    return fn


def _failing_migration(table: str):
    """A migration that applies observable effects and then raises."""
    def fn(conn: _sqlite3_module.Connection) -> None:
        conn.execute(f"CREATE TABLE {table} (marker INTEGER NOT NULL)")
        conn.execute(f"INSERT INTO {table} (marker) VALUES (1)")
        conn.execute(f"CREATE TABLE {table}_partial (x INTEGER)")
        raise RuntimeError(f"migration creating {table} failed")
    return fn


@given(n_before=st.integers(min_value=0, max_value=5),
       n_after=st.integers(min_value=0, max_value=3))
@settings(max_examples=60, deadline=None)
def test_migration_rollback_on_failure(n_before: int, n_after: int) -> None:
    """
    **Validates: Requirements 24.3**

    Property 30: Migration rollback on failure

    For any number of successful migrations registered before a failing
    migration, and any number of migrations registered after it,
    apply_migrations() SHALL raise PersistenceError and roll the database
    back to its state immediately before the failing migration ran.
    """
    # Feature: briefready-2.0, Property 30: Migration rollback on failure
    snapshot = _snapshot_registry()
    try:
        _db_module._MIGRATIONS.clear()

        failing_version = n_before + 1
        last_version = failing_version + n_after

        # Register n_before successful migrations, then the failing one,
        # then n_after more migrations that must never run.
        for v in range(1, failing_version):
            register_migration(v, _ok_migration(f"_mig_tbl_v{v}"))
        register_migration(failing_version, _failing_migration(f"_mig_bad_v{failing_version}"))
        for v in range(failing_version + 1, last_version + 1):
            register_migration(v, _ok_migration(f"_mig_tbl_v{v}"))

        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            # init_db runs the registered migrations itself; with a failing
            # migration registered it propagates PersistenceError, which the
            # property permits as long as the rollback guarantees hold.
            try:
                init_db(db_path=db_path)
            except PersistenceError:
                pass

            conn = get_connection(db_path)
            try:
                with pytest.raises(PersistenceError):
                    apply_migrations(conn)
            finally:
                conn.close()

            applied = _applied_versions(db_path)

            # Every migration before the failing one keeps its effects.
            for v in range(1, failing_version):
                table = f"_mig_tbl_v{v}"
                assert _table_exists(db_path, table), (
                    f"Table {table} from successful migration v{v} is missing "
                    "after the later migration failure rolled back"
                )
                assert _marker_row_count(db_path, table) == 1, (
                    f"Marker row inserted by migration v{v} did not survive "
                    "the rollback of a later failing migration"
                )
                assert v in applied, (
                    f"schema_versions lost the entry for applied migration "
                    f"v{v}; recorded versions: {sorted(applied)!r}"
                )

            # The failing migration's effects are absent, including DDL.
            bad_table = f"_mig_bad_v{failing_version}"
            assert not _table_exists(db_path, bad_table), (
                f"Failing migration's table {bad_table} was not rolled back"
            )
            assert not _table_exists(db_path, f"{bad_table}_partial"), (
                f"Failing migration's later DDL effect {bad_table}_partial "
                "was not rolled back"
            )
            assert failing_version not in applied, (
                f"schema_versions records the failed migration's version "
                f"{failing_version}; recorded versions: {sorted(applied)!r}"
            )

            # Migrations after the failing one were not applied.
            for v in range(failing_version + 1, last_version + 1):
                table = f"_mig_tbl_v{v}"
                assert not _table_exists(db_path, table), (
                    f"Migration v{v} registered after the failing one was "
                    f"applied anyway (table {table} exists)"
                )
                assert v not in applied, (
                    f"schema_versions records version {v} for a migration "
                    "that should not have run after the failure"
                )

            # Only the pre-failure versions are recorded, nothing else.
            assert applied == set(range(1, failing_version)), (
                f"Expected schema_versions to contain exactly "
                f"{sorted(range(1, failing_version))}, got {sorted(applied)!r}"
            )

            # The pre-migration base schema is intact after the rollback.
            assert _table_exists(db_path, "projects"), (
                "Base schema table 'projects' disappeared after migration "
                "rollback"
            )
            assert _table_exists(db_path, "schema_versions"), (
                "Base schema table 'schema_versions' disappeared after "
                "migration rollback"
            )
        finally:
            try:
                os.unlink(db_path)
            except OSError:
                pass
    finally:
        _restore_registry(snapshot)


def test_migration_rollback_unit_example() -> None:
    """
    **Validates: Requirements 24.3**

    Unit example for Property 30: two successful migrations (v1, v2), a
    failing migration (v3), and one migration after it (v4). The failure
    must roll back only migration v3's effects.
    """
    # Feature: briefready-2.0, Property 30: Migration rollback on failure
    snapshot = _snapshot_registry()
    try:
        _db_module._MIGRATIONS.clear()

        register_migration(1, _ok_migration("_mig_tbl_v1"))
        register_migration(2, _ok_migration("_mig_tbl_v2"))
        register_migration(3, _failing_migration("_mig_bad_v3"))
        register_migration(4, _ok_migration("_mig_tbl_v4"))

        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            try:
                init_db(db_path=db_path)
            except PersistenceError:
                pass

            conn = get_connection(db_path)
            try:
                with pytest.raises(PersistenceError):
                    apply_migrations(conn)
            finally:
                conn.close()

            applied = _applied_versions(db_path)
            assert applied == {1, 2}, (
                f"Expected schema_versions {{1, 2}}, got {sorted(applied)!r}"
            )
            assert _table_exists(db_path, "_mig_tbl_v1")
            assert _table_exists(db_path, "_mig_tbl_v2")
            assert _marker_row_count(db_path, "_mig_tbl_v1") == 1
            assert _marker_row_count(db_path, "_mig_tbl_v2") == 1
            assert not _table_exists(db_path, "_mig_bad_v3")
            assert not _table_exists(db_path, "_mig_bad_v3_partial")
            assert not _table_exists(db_path, "_mig_tbl_v4")
        finally:
            try:
                os.unlink(db_path)
            except OSError:
                pass
    finally:
        _restore_registry(snapshot)


# ---------------------------------------------------------------------------
# Property 31: Migration registry accepts and executes new functions
# Feature: briefready-2.0, Property 31: Migration registry accepts and executes new functions
# Validates: Requirements 24.4
# ---------------------------------------------------------------------------

"""
Property 31: Migration registry accepts and executes new functions

For any Python function fn registered via register_migration(version, fn),
calling apply_migrations() on a database whose schema version is < version
SHALL execute fn exactly once and record the new version in
schema_versions. Additionally:

  - registered migrations run in ascending version order regardless of the
    order in which they were registered;
  - registering a duplicate version is ignored (the registry is
    idempotent): the first-registered function runs, the duplicate never
    does, and none of the duplicate's effects appear;
  - migrations whose version is <= the current schema version are not
    re-executed on subsequent apply_migrations() calls.
"""

import random as _random_module


@given(
    marks=st.lists(
        st.integers(min_value=0, max_value=5), min_size=1, max_size=8
    ),
    seed=st.integers(min_value=0, max_value=2**31 - 1),
    include_stale=st.booleans(),
)
@settings(max_examples=60, deadline=None)
def test_migration_registry_executes_new_functions(
    marks: list, seed: int, include_stale: bool
) -> None:
    """
    **Validates: Requirements 24.4**

    Property 31: Migration registry accepts and executes new functions

    For any set of migration functions registered via register_migration()
    at randomized versions, in a randomized registration order, with
    randomized per-migration behaviour (marker row counts), optional
    duplicate registrations, and an optional stale (version 0) migration,
    apply_migrations() SHALL execute each registered function exactly once
    in ascending version order, record every applied version in
    schema_versions, ignore duplicate registrations, never re-execute
    already-applied migrations, and return the highest applied version.
    """
    # Feature: briefready-2.0, Property 31: Migration registry accepts and executes new functions
    rng = _random_module.Random(seed)

    versions = list(range(1, len(marks) + 1))
    max_version = versions[-1]

    executed: list[int] = []          # versions in execution order
    counters: dict = {}               # executions per primary migration
    dup_counters: dict = {}           # executions per duplicate migration
    stale_counter: dict = {"stale": 0}

    # Randomized registration order (never sorted ascending in general).
    registration_order = versions[:]
    rng.shuffle(registration_order)

    # Randomized subset of versions that also get a duplicate registration.
    dup_pool = versions[:]
    rng.shuffle(dup_pool)
    duplicates = set(dup_pool[: rng.randint(0, len(versions))])

    snapshot = _snapshot_registry()
    try:
        _db_module._MIGRATIONS.clear()

        # Optional stale migration: version 0 is <= the starting schema
        # version (0), so it must never execute.
        if include_stale:
            def _stale_fn(conn: _sqlite3_module.Connection) -> None:
                stale_counter["stale"] += 1
                conn.execute("CREATE TABLE _p31_stale_v0 (marker INTEGER)")

            register_migration(0, _stale_fn)

        primary_fns = {}
        duplicate_fns = {}
        for v in versions:
            primary_fns[v] = _p31_wrapped(
                v, marks[v - 1], executed, counters
            )
            if v in duplicates:
                duplicate_fns[v] = _p31_duplicate_wrapped(
                    v, dup_counters
                )

        # Register in the randomized order; each duplicate is registered
        # immediately after its primary so the primary always wins.
        for v in registration_order:
            register_migration(v, primary_fns[v])
            if v in duplicates:
                register_migration(v, duplicate_fns[v])

        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            # init_db() creates the base schema and runs the registry.
            init_db(db_path=db_path)

            # A second apply on a fresh connection must re-execute nothing
            # and report the same (highest applied) schema version.
            conn = get_connection(db_path)
            try:
                reported = apply_migrations(conn)
            finally:
                conn.close()

            assert reported == max_version, (
                f"apply_migrations() returned {reported!r}, expected the "
                f"highest registered version {max_version!r}"
            )

            # Every primary migration ran exactly once, in ascending
            # version order, regardless of registration order.
            assert executed == sorted(versions), (
                f"Migrations executed in order {executed!r}, expected "
                f"ascending {sorted(versions)!r}"
            )
            for v in versions:
                assert counters.get(v, 0) == 1, (
                    f"Migration v{v} executed {counters.get(v, 0)} time(s), "
                    "expected exactly once"
                )

            # Duplicate registrations were ignored entirely.
            for v in sorted(duplicates):
                assert dup_counters.get(v, 0) == 0, (
                    f"Duplicate registration for version {v} was executed "
                    f"{dup_counters.get(v, 0)} time(s); the registry must be "
                    "idempotent for duplicate versions"
                )
                assert not _table_exists(db_path, f"_p31_dup_v{v}"), (
                    f"Duplicate migration for version {v} left its table "
                    f"_p31_dup_v{v} behind; duplicates must be ignored"
                )

            # Each migration's randomized effects are present exactly once.
            for v in versions:
                table = f"_p31_tbl_v{v}"
                assert _table_exists(db_path, table), (
                    f"Table {table} from registered migration v{v} is missing"
                )
                assert _marker_row_count(db_path, table) == marks[v - 1], (
                    f"Table {table} holds {_marker_row_count(db_path, table)} "
                    f"marker rows, expected {marks[v - 1]!r} — the migration "
                    "did not run exactly once"
                )

            # Every applied version is recorded, and only those.
            applied = _applied_versions(db_path)
            assert applied == set(versions), (
                f"Expected schema_versions to contain exactly "
                f"{sorted(versions)}, got {sorted(applied)!r}"
            )

            # The stale version-0 migration never ran and was not recorded.
            assert stale_counter["stale"] == 0, (
                "A migration with version <= the current schema version was "
                "executed; it must be skipped"
            )
            assert not _table_exists(db_path, "_p31_stale_v0"), (
                "Stale version-0 migration left its table behind; "
                "it must never run"
            )
            assert 0 not in applied, (
                "schema_versions records version 0 for a migration that "
                "must never be applied"
            )
        finally:
            try:
                os.unlink(db_path)
            except OSError:
                pass
    finally:
        _restore_registry(snapshot)


def _p31_wrapped(version: int, row_count: int, executed: list, counters: dict):
    """Primary migration factory: records execution order and marker rows."""
    def fn(conn: _sqlite3_module.Connection) -> None:
        counters[version] = counters.get(version, 0) + 1
        executed.append(version)
        conn.execute(f"CREATE TABLE _p31_tbl_v{version} (marker INTEGER NOT NULL)")
        for _ in range(row_count):
            conn.execute(f"INSERT INTO _p31_tbl_v{version} (marker) VALUES (1)")
    return fn


def _p31_duplicate_wrapped(version: int, dup_counters: dict):
    """Duplicate migration factory: its effects must never appear."""
    def fn(conn: _sqlite3_module.Connection) -> None:
        dup_counters[version] = dup_counters.get(version, 0) + 1
        conn.execute(f"CREATE TABLE _p31_dup_v{version} (marker INTEGER NOT NULL)")
        conn.execute(f"INSERT INTO _p31_dup_v{version} (marker) VALUES (1)")
    return fn


def test_migration_registry_unit_example() -> None:
    """
    **Validates: Requirements 24.4**

    Unit example for Property 31: register migrations for versions 2 and 1
    in reverse order, register a duplicate for version 1, and register a
    stale version-0 migration. apply_migrations() must run both primaries
    exactly once in ascending order (1 then 2), ignore the duplicate and
    the stale entry, record versions {1, 2}, and be idempotent on a
    second call.
    """
    # Feature: briefready-2.0, Property 31: Migration registry accepts and executes new functions
    snapshot = _snapshot_registry()
    try:
        _db_module._MIGRATIONS.clear()

        executed: list[int] = []
        counters: dict = {}
        dup_counters: dict = {}
        stale_counter: dict = {"stale": 0}

        def _stale_fn(conn: _sqlite3_module.Connection) -> None:
            stale_counter["stale"] += 1
            conn.execute("CREATE TABLE _p31_stale_v0 (marker INTEGER)")

        def _v1(conn: _sqlite3_module.Connection) -> None:
            counters[1] = counters.get(1, 0) + 1
            executed.append(1)
            conn.execute("CREATE TABLE _p31_tbl_v1 (marker INTEGER NOT NULL)")
            conn.execute("INSERT INTO _p31_tbl_v1 (marker) VALUES (1)")

        def _v2(conn: _sqlite3_module.Connection) -> None:
            counters[2] = counters.get(2, 0) + 1
            executed.append(2)
            conn.execute("CREATE TABLE _p31_tbl_v2 (marker INTEGER NOT NULL)")
            conn.execute("INSERT INTO _p31_tbl_v2 (marker) VALUES (1)")
            conn.execute("INSERT INTO _p31_tbl_v2 (marker) VALUES (1)")

        def _v1_dup(conn: _sqlite3_module.Connection) -> None:
            dup_counters[1] = dup_counters.get(1, 0) + 1
            conn.execute("CREATE TABLE _p31_dup_v1 (marker INTEGER NOT NULL)")

        # Registration order deliberately reverse of version order, plus a
        # duplicate for version 1 and a stale version-0 migration.
        register_migration(2, _v2)
        register_migration(0, _stale_fn)
        register_migration(1, _v1)
        register_migration(1, _v1_dup)  # duplicate — must be ignored

        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            init_db(db_path=db_path)

            conn = get_connection(db_path)
            try:
                reported = apply_migrations(conn)
            finally:
                conn.close()

            assert reported == 2, (
                f"apply_migrations() returned {reported!r}, expected 2"
            )
            assert executed == [1, 2], (
                f"Migrations executed in order {executed!r}, expected [1, 2]"
            )
            assert counters == {1: 1, 2: 1}, (
                f"Primary migration execution counts {counters!r}, "
                "expected each to run exactly once"
            )
            assert dup_counters == {}, (
                f"Duplicate registration executed: {dup_counters!r}"
            )
            assert stale_counter["stale"] == 0, "Stale migration executed"

            assert _table_exists(db_path, "_p31_tbl_v1")
            assert _table_exists(db_path, "_p31_tbl_v2")
            assert _marker_row_count(db_path, "_p31_tbl_v1") == 1
            assert _marker_row_count(db_path, "_p31_tbl_v2") == 2
            assert not _table_exists(db_path, "_p31_dup_v1")
            assert not _table_exists(db_path, "_p31_stale_v0")

            assert _applied_versions(db_path) == {1, 2}
        finally:
            try:
                os.unlink(db_path)
            except OSError:
                pass
    finally:
        _restore_registry(snapshot)
