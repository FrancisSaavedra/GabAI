"""Structured conversational state helper for GabAI."""

from typing import Optional

from app.db import Row


def get_ordered_active_fields(session: Row) -> list[Row]:
    """Return active form fields sorted by question order."""
    return sorted(
        [f for f in session.template.fields if f.is_active],
        key=lambda f: (f.sort_order, f.id),
    )


def get_answers_map(session: Row) -> dict[int, Row]:
    """Map field_id -> answer row for quick lookup."""
    return {ans.field_id: ans for ans in session.answers}


def get_next_unanswered_index(
    fields: list[Row],
    answers_map: dict[int, Row],
) -> Optional[int]:
    """Return 0-based index of the first required/unanswered field, or None if complete."""
    for idx, field in enumerate(fields):
        ans = answers_map.get(field.id)
        if not ans:
            return idx
        if field.requires_confirmation and not ans.is_confirmed:
            return idx
    return None
