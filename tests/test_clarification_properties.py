# Feature: briefready-2.0, Property 23: Clarification history entry completeness

"""
Property 23: Clarification history entry completeness
Validates: Requirements 8.6

WHEN a user saves a clarification answer, the Clarification_Studio SHALL add
an entry to the Clarification History recording:
  - the question ID (via context — the entry is attached to the Question object)
  - the outcome (yes/no/unsure)
  - the answer text
  - a timestamp

For any Question and any (outcome, text) pair, calling record_history_entry()
SHALL:
  1. Append exactly one new entry to q.history.
  2. The entry SHALL contain keys: "outcome", "text", "timestamp".
  3. "outcome" SHALL be one of {"yes", "no", "unsure"}.
  4. "text" SHALL equal the input text.
  5. "timestamp" SHALL be a non-empty string.
  6. Calling N times produces exactly N entries (append semantics, no truncation).
"""

from datetime import datetime

from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st

from core.schemas import Question


# ── Helper function (pure logic; will be wired into app.py in task 10) ─

def record_history_entry(question: Question, outcome: str, text: str) -> Question:
    """Append a structured history entry to a Question's history list.

    Args:
        question: The Question object to update.
        outcome:  One of "yes", "no", "unsure".
        text:     The non-empty answer text supplied by the user.

    Returns:
        The same Question object with one new entry appended to .history.
    """
    question.history.append(
        {
            "outcome": outcome,
            "text": text,
            "timestamp": datetime.now().isoformat(),
        }
    )
    return question


# ── Shared strategies ──────────────────────────────────────────────────

_outcome = st.sampled_from(["yes", "no", "unsure"])

_answer_text = st.text(
    alphabet=st.characters(
        whitelist_categories=("Ll", "Lu", "Nd", "Zs", "Po"),
        max_codepoint=0x2FFF,
    ),
    min_size=1,
    max_size=200,
)

_priority = st.sampled_from(["P1", "P2", "P3"])


@st.composite
def questions(draw: st.DrawFn) -> Question:
    """Generate a Question with an empty history (simulating a fresh question)."""
    return Question(
        id=draw(st.text(alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", min_size=1, max_size=8)),
        question=draw(st.text(min_size=1, max_size=80)),
        reason=draw(st.text(min_size=1, max_size=80)),
        priority=draw(_priority),
        impact=draw(st.text(min_size=1, max_size=80)),
        history=[],
    )


# ── Property 23 ────────────────────────────────────────────────────────

@given(
    question=questions(),
    outcome=_outcome,
    text=_answer_text,
)
@settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
def test_property23_history_entry_has_required_keys(
    question: Question,
    outcome: str,
    text: str,
) -> None:
    """
    **Validates: Requirements 8.6**

    Property: after one call to record_history_entry(), q.history gains exactly
    one entry containing the required keys "outcome", "text", and "timestamp",
    with correct values and correct types.
    """
    before = len(question.history)

    record_history_entry(question, outcome, text)

    # Exactly one entry added
    assert len(question.history) == before + 1

    entry = question.history[-1]

    # Required keys present
    assert "outcome" in entry, "Entry missing 'outcome' key"
    assert "text" in entry, "Entry missing 'text' key"
    assert "timestamp" in entry, "Entry missing 'timestamp' key"

    # outcome is one of the three valid values
    assert entry["outcome"] in {"yes", "no", "unsure"}, (
        f"outcome {entry['outcome']!r} is not one of yes/no/unsure"
    )
    assert entry["outcome"] == outcome, (
        f"Stored outcome {entry['outcome']!r} does not match input {outcome!r}"
    )

    # text equals the input and is non-empty
    assert isinstance(entry["text"], str) and len(entry["text"]) > 0, (
        "Entry 'text' must be a non-empty string"
    )
    assert entry["text"] == text, (
        f"Stored text {entry['text']!r} does not match input {text!r}"
    )

    # timestamp is a non-empty string
    assert isinstance(entry["timestamp"], str) and len(entry["timestamp"]) > 0, (
        "Entry 'timestamp' must be a non-empty string"
    )


@given(
    question=questions(),
    entries=st.lists(
        st.tuples(_outcome, _answer_text),
        min_size=0,
        max_size=20,
    ),
)
@settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
def test_property23_multiple_entries_accumulate(
    question: Question,
    entries: list[tuple[str, str]],
) -> None:
    """
    **Validates: Requirements 8.6**

    Property: calling record_history_entry() N times results in exactly N
    entries in q.history, in insertion order (append semantics — no
    truncation, no deduplication).
    """
    for outcome, text in entries:
        record_history_entry(question, outcome, text)

    assert len(question.history) == len(entries), (
        f"Expected {len(entries)} history entries, got {len(question.history)}"
    )

    # Verify insertion order: outcome and text must match in sequence
    for i, (expected_outcome, expected_text) in enumerate(entries):
        entry = question.history[i]
        assert entry["outcome"] == expected_outcome, (
            f"Entry {i}: outcome mismatch — expected {expected_outcome!r}, "
            f"got {entry['outcome']!r}"
        )
        assert entry["text"] == expected_text, (
            f"Entry {i}: text mismatch — expected {expected_text!r}, "
            f"got {entry['text']!r}"
        )
        assert isinstance(entry["timestamp"], str) and len(entry["timestamp"]) > 0, (
            f"Entry {i}: timestamp must be a non-empty string"
        )


# ── Property 24: Undo/redo round-trip ──────────────────────────────────
# Feature: briefready-2.0, Property 24: Undo/redo round-trip
# Validates: Requirements 8.7, 8.8
#
# The undo/redo stack operates on (question_id, outcome, answer_text) tuples.
# Pure simulation (no Streamlit session state):
#   - answers: dict mapping question_id → (outcome, text)
#   - undo_stack: list of (question_id, old_outcome, old_text) snapshots
#   - redo_stack: list of (question_id, outcome, text) snapshots
#
# Save operation:
#   push (q_id, current_outcome, current_text) onto undo_stack,
#   clear redo_stack, store new answer.
#
# Undo:
#   pop from undo_stack, push (q_id, current_outcome, current_text) to redo_stack,
#   restore previous answer (or remove it if the snapshot signals "no prior answer").
#
# Redo:
#   pop from redo_stack, push current snapshot to undo_stack, re-apply the answer.


_SENTINEL = None  # Represents "no prior answer exists for this question"


def _save_answer(
    answers: dict,
    undo_stack: list,
    redo_stack: list,
    question_id: str,
    outcome: str,
    text: str,
) -> None:
    """Simulate pressing 'Save answer' in the Clarification Studio."""
    # Record old state so it can be undone
    old = answers.get(question_id, _SENTINEL)
    undo_stack.append((question_id, old))
    # Saving a new answer clears the redo path
    redo_stack.clear()
    answers[question_id] = (outcome, text)


def _undo(answers: dict, undo_stack: list, redo_stack: list) -> None:
    """Simulate pressing 'Undo' in the Clarification Studio."""
    if not undo_stack:
        return
    question_id, old_state = undo_stack.pop()
    # Push current state onto redo stack so it can be redone
    current = answers.get(question_id, _SENTINEL)
    redo_stack.append((question_id, current))
    # Restore previous state
    if old_state is _SENTINEL:
        answers.pop(question_id, None)
    else:
        answers[question_id] = old_state


def _redo(answers: dict, undo_stack: list, redo_stack: list) -> None:
    """Simulate pressing 'Redo' in the Clarification Studio."""
    if not redo_stack:
        return
    question_id, redo_state = redo_stack.pop()
    # Push current state onto undo stack
    current = answers.get(question_id, _SENTINEL)
    undo_stack.append((question_id, current))
    # Re-apply the redone state
    if redo_state is _SENTINEL:
        answers.pop(question_id, None)
    else:
        answers[question_id] = redo_state


# Strategy for one answer event
_answer_event = st.tuples(
    st.text(
        alphabet=st.characters(whitelist_categories=("Ll", "Lu", "Nd")),
        min_size=1,
        max_size=20,
    ),  # question_id
    st.sampled_from(["yes", "no", "unsure"]),  # outcome
    st.text(max_size=200),                     # answer text
)


@given(st.lists(_answer_event, min_size=1, max_size=10))
@settings(max_examples=300, suppress_health_check=[HealthCheck.too_slow])
def test_property24_undo_all_clears_answers(answer_events: list) -> None:
    """
    **Validates: Requirements 8.7**

    Property: after applying N save operations then undoing all N of them,
    the answers dict is empty (every answer has been removed).
    """
    answers: dict = {}
    undo_stack: list = []
    redo_stack: list = []

    for q_id, outcome, text in answer_events:
        _save_answer(answers, undo_stack, redo_stack, q_id, outcome, text)

    # Undo everything
    for _ in range(len(answer_events)):
        _undo(answers, undo_stack, redo_stack)

    assert answers == {}, (
        f"After undoing all saves, answers should be empty but got: {answers}"
    )
    assert undo_stack == [], (
        f"undo_stack should be empty after undoing all saves, got: {undo_stack}"
    )


@given(st.lists(_answer_event, min_size=1, max_size=10))
@settings(max_examples=300, suppress_health_check=[HealthCheck.too_slow])
def test_property24_redo_after_full_undo_restores_answers(answer_events: list) -> None:
    """
    **Validates: Requirements 8.7, 8.8**

    Property: after applying N saves, undoing all N, then redoing all N,
    the answers dict matches the last saved value for each question_id
    (i.e. the final state from each question's last save).
    """
    answers: dict = {}
    undo_stack: list = []
    redo_stack: list = []

    # Apply all saves and record the expected final state per question
    expected: dict = {}
    for q_id, outcome, text in answer_events:
        _save_answer(answers, undo_stack, redo_stack, q_id, outcome, text)
        expected[q_id] = (outcome, text)

    # Undo all
    for _ in range(len(answer_events)):
        _undo(answers, undo_stack, redo_stack)

    assert answers == {}, "Precondition: undo all should clear answers"

    # Redo all — redoes stack is LIFO so answers rebuild in reverse-undo order
    redo_count = len(redo_stack)
    for _ in range(redo_count):
        _redo(answers, undo_stack, redo_stack)

    assert redo_stack == [], (
        f"redo_stack should be empty after redoing everything, got: {redo_stack}"
    )

    # Every question that was ever saved must have its last-saved answer back
    for q_id, expected_val in expected.items():
        assert q_id in answers, (
            f"Question {q_id!r} missing from answers after full redo"
        )
        assert answers[q_id] == expected_val, (
            f"Question {q_id!r}: expected {expected_val}, got {answers[q_id]}"
        )


@given(_answer_event)
@settings(max_examples=300, suppress_health_check=[HealthCheck.too_slow])
def test_property24_single_answer_round_trip(event: tuple) -> None:
    """
    **Validates: Requirements 8.7, 8.8**

    Property: save → undo → redo for a single answer is a perfect round-trip.
    After redo the answers dict is identical to its state right after the save.
    """
    q_id, outcome, text = event
    answers: dict = {}
    undo_stack: list = []
    redo_stack: list = []

    _save_answer(answers, undo_stack, redo_stack, q_id, outcome, text)
    snapshot_after_save = dict(answers)

    _undo(answers, undo_stack, redo_stack)
    # After undo: answer removed (question had no prior answer)
    assert q_id not in answers, (
        f"After undo, question {q_id!r} should not be in answers"
    )
    # Undone item must be on the redo stack
    assert len(redo_stack) == 1, (
        f"After undo, redo_stack should have 1 item, got {len(redo_stack)}"
    )

    _redo(answers, undo_stack, redo_stack)
    # After redo: answers restored to post-save state
    assert answers == snapshot_after_save, (
        f"After redo, answers {answers} != snapshot {snapshot_after_save}"
    )
    # Redone item must be back on the undo stack
    assert len(undo_stack) == 1, (
        f"After redo, undo_stack should have 1 item, got {len(undo_stack)}"
    )
    assert redo_stack == [], (
        f"After redo, redo_stack should be empty, got: {redo_stack}"
    )


@given(st.lists(_answer_event, min_size=2, max_size=10))
@settings(max_examples=300, suppress_health_check=[HealthCheck.too_slow])
def test_property24_undo_places_item_on_redo_stack(answer_events: list) -> None:
    """
    **Validates: Requirements 8.7**

    Property: after one undo, the redo_stack grows by exactly one item and
    the undo_stack shrinks by exactly one item.
    """
    answers: dict = {}
    undo_stack: list = []
    redo_stack: list = []

    for q_id, outcome, text in answer_events:
        _save_answer(answers, undo_stack, redo_stack, q_id, outcome, text)

    undo_len_before = len(undo_stack)
    redo_len_before = len(redo_stack)  # always 0 here (saves clear redo)

    _undo(answers, undo_stack, redo_stack)

    assert len(undo_stack) == undo_len_before - 1, (
        "Undo should shrink undo_stack by exactly 1"
    )
    assert len(redo_stack) == redo_len_before + 1, (
        "Undo should grow redo_stack by exactly 1"
    )


@given(st.lists(_answer_event, min_size=1, max_size=10))
@settings(max_examples=300, suppress_health_check=[HealthCheck.too_slow])
def test_property24_redo_places_item_on_undo_stack(answer_events: list) -> None:
    """
    **Validates: Requirements 8.8**

    Property: after one redo, the undo_stack grows by exactly one item and
    the redo_stack shrinks by exactly one item.
    """
    answers: dict = {}
    undo_stack: list = []
    redo_stack: list = []

    for q_id, outcome, text in answer_events:
        _save_answer(answers, undo_stack, redo_stack, q_id, outcome, text)

    # Need at least one item on redo_stack — undo one first
    _undo(answers, undo_stack, redo_stack)

    undo_len_before = len(undo_stack)
    redo_len_before = len(redo_stack)

    _redo(answers, undo_stack, redo_stack)

    assert len(undo_stack) == undo_len_before + 1, (
        "Redo should grow undo_stack by exactly 1"
    )
    assert len(redo_stack) == redo_len_before - 1, (
        "Redo should shrink redo_stack by exactly 1"
    )
