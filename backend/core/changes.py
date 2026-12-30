"""Version comparison and requirement edits. Pure Python: no UI, database or HTTP."""


def diff_requirements(previous, latest) -> dict:
    """Compare two requirement lists by ID. Changed description or status counts as modified."""
    old = {r.id: (r.description, r.status) for r in previous}
    new = {r.id: (r.description, r.status) for r in latest}
    return {
        "added": [i for i in new if i not in old],
        "removed": [i for i in old if i not in new],
        "modified": [i for i in new if i in old and new[i] != old[i]],
        "unchanged": [i for i in new if i in old and new[i] == old[i]],
    }


def stability_percent(previous, latest) -> float:
    """Unchanged requirements as a share of every requirement in either version."""
    d = diff_requirements(previous, latest)
    total = sum(len(v) for v in d.values())
    return round(100 * len(d["unchanged"]) / total, 1) if total else 100.0


def latest_two(versions):
    """(previous, latest) by version number, whatever order they arrive in. None if fewer than two."""
    ordered = sorted(versions, key=lambda v: v.version_number)
    return (ordered[-2], ordered[-1]) if len(ordered) >= 2 else None


def set_moscow(requirement_lists, requirement_id: str, priority: str, timestamp: str) -> None:
    """Write a manual priority into every list that holds this requirement."""
    if priority not in ("Must", "Should", "Could", "Won't"):
        raise ValueError(f"Unknown MoSCoW priority: {priority!r}")
    for requirements in requirement_lists:
        for r in requirements:
            if r.id == requirement_id:
                r.moscow = priority
                r.moscow_justification = "Manual: " + priority
                r.moscow_changed_at = timestamp
