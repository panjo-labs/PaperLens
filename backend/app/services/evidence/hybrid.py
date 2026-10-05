"""Combine rule-based evidence with model evidence.

Policy ("fill the gaps"): the deterministic value always wins where it exists; the model only fills fields the
rules left UNAVAILABLE. Reasons: the rules' values are the ones we have measured and they are conservative, and a
model value that disagrees with a rule value is a warning sign worth recording, not a reason to overwrite.
Every model value was already verified against the paper's text (see llm_extractor.py).

If the policy should change (for example "the model wins"), change it here, with evaluation evidence.
"""

from app.schemas.evidence import Evidence, FieldStatus


def _comparable(name: str, field) -> object:
    """A simple value to compare for disagreement; None for fields whose wording legitimately differs."""
    if name == "sample_size":
        return (field.participants, field.studies)
    if name in ("study_design", "population", "intervention", "comparator"):
        return " ".join(str(field.value).split()).lower()
    if name == "outcomes":
        return frozenset(v.lower() for v in field.values)
    return None  # findings / limitations are sets of sentences: no meaningful equality


def merge_llm_evidence(base: Evidence, llm: Evidence) -> tuple[Evidence, list[str]]:
    """Return (merged evidence, names of fields where both had a value and they DISAGREE)."""
    updates = {}
    taken: list[str] = []
    conflicts: list[str] = []
    for name in Evidence.FIELD_NAMES:
        ours, theirs = getattr(base, name), getattr(llm, name)
        if theirs.status is FieldStatus.UNAVAILABLE:
            continue
        if ours.status is FieldStatus.UNAVAILABLE:
            updates[name] = theirs
            taken.append(name)
        else:
            comparable = _comparable(name, ours)
            if comparable is not None and comparable != _comparable(name, theirs):
                conflicts.append(name)

    if not taken:
        return base, conflicts
    merged = base.model_copy(
        update={**updates, "extractor": f"{base.extractor}+{llm.extractor}", "llm_fields": [*base.llm_fields, *taken]}
    )
    return merged, conflicts
