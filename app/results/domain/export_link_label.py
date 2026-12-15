"""Short stable labels for admin links to result exports."""

from __future__ import annotations

import re

from app.events.data.models import Event
from app.results.domain.category_from_filename import determine_category_from_filename


def _slug(text: str) -> str:
    lowered = text.lower().strip()
    slug = re.sub(r"[^a-z0-9]+", "_", lowered)
    return slug.strip("_") or "venue"


def _location_slug(event: Event) -> str:
    if event.location and event.location.strip():
        return _slug(event.location)
    if event.name and event.name.strip():
        name = event.name.strip()
        if ":" in name:
            name = name.split(":", 1)[-1].strip()
        return _slug(name)
    return "venue"


def export_link_label(event: Event, filename: str) -> str:
    """Format: {year}_{round}_{location}_{category} e.g. 2026_2_duke_of_york_womens."""
    category = determine_category_from_filename(filename)
    if category in {"skip", "unknown"}:
        category = "other"
    return f"{event.year}_{event.round_number}_{_location_slug(event)}_{category}"